"""AI 辅助多轮问诊:判断信息充分度、生成追问、生成综合诊断。

统一封装对底层大模型的同步调用,并对无可用模型时提供启发式回退。
"""
import json
import logging
import re
from typing import Dict, Any, List, Optional

from app.services.ai.manager import get_sync_manager
from app.services.rag.prompt import build_rag_context, DIAGNOSIS_SYSTEM_PROMPT_TEMPLATE
from app.config import settings
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, ValidationError
from app.services.rag.prompt import UNTRUSTED_DATA_RULE, visible_documents
from app.services.rag.evidence import check_dose_answer
from app.services.rag.references import format_references

logger = logging.getLogger(__name__)


class DiagnosisAssessment(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    sufficient: StrictBool
    questions: List[StrictStr] = Field(max_length=3)
    preliminary_diagnosis: StrictStr
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    reason: StrictStr


_ASSESS_SYSTEM = """你是"AI赋农"的农业病虫害智能问诊助手。请根据已知信息判断是否足以给出辅助判断。
只输出 JSON,不要输出多余文字。字段:
{
  "sufficient": true/false,
  "questions": ["关键追问1", "关键追问2"],
  "preliminary_diagnosis": "可能病虫害名称或方向",
  "confidence": 0.0-1.0,
  "reason": "简要理由"
}
若信息不足,questions 给出1-3个最关键的追问;若信息充分,questions 为空数组。"""


def _extract_json(text: str) -> Optional[dict]:
    if not text:
        return None
    # 去除 markdown 代码块
    text = re.sub(r"```(?:json)?", "", text).strip("` \n")
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def _call_llm(messages: List[Dict[str, str]], system_prompt: str,
              temperature: float = 0.3, max_tokens: int = 1200) -> Optional[str]:
    try:
        manager = get_sync_manager()
        provider = manager.get()
        return provider.chat(messages, system_prompt=system_prompt,
                             temperature=temperature, max_tokens=max_tokens)
    except Exception as e:
        logger.warning("问诊 LLM 调用失败: %s", e, exc_info=True)
        return None


def assess_diagnosis(
    crop: str,
    symptoms: List[str],
    conditions: str = "",
    medications: str = "",
    retrieved_docs: Optional[List[Dict[str, Any]]] = None,
    image_analysis: str = "",
) -> Dict[str, Any]:
    """判断信息是否充分,并生成追问。"""
    context = build_rag_context(retrieved_docs or [],
                                max_chars_per_doc=settings.LOCAL_CONTEXT_CHARS if settings.LOCAL_ONLY else None)
    user_prompt = (
        f"作物: {crop or '未知'}\n"
        f"症状描述: {'；'.join(symptoms) if symptoms else '无'}\n"
        f"环境条件: {conditions or '未知'}\n"
        f"既往用药: {medications or '无'}\n"
        f"图片分析: {image_analysis or '无'}\n\n"
        f"参考知识:\n{context}"
    )
    raw = _call_llm([{"role": "user", "content": user_prompt}], _ASSESS_SYSTEM + UNTRUSTED_DATA_RULE,
                    max_tokens=300 if settings.LOCAL_ONLY else 1200)
    parsed = _extract_json(raw) if raw else None
    if parsed:
        try:
            return DiagnosisAssessment.model_validate(parsed).model_dump()
        except ValidationError:
            logger.warning('诊断充分度输出不符合 schema，采用保守路径')

    # 启发式回退
    missing_symptoms = not symptoms or sum(len(s or "") for s in symptoms) < 15
    questions = []
    if not crop:
        questions.append("请问是哪种作物出现了问题？")
    if missing_symptoms:
        questions.append("请问叶片/果实/茎秆具体表现是什么？（如发黄、斑点、卷曲、霉层等）")
    questions.append("最近田间温湿度如何？是否连续阴雨或高湿？")
    return {
        "sufficient": False,
        "questions": questions[:3],
        "preliminary_diagnosis": "",
        "confidence": 0.0,
        "reason": "模型不可用或输出校验失败，需要补充信息或人工复核",
    }


# ---------------- 诊断结果分段 ----------------
# 大模型返回的是一整篇 Markdown 长文，而前端结果页需要「诊断结论 / 治疗方案 / 预防建议」三段。
# 这里按标题行切块归类：识别得出就拆分，识别不出（格式异常）则整段回退到 final_diagnosis，
# 解析失败的代价只是「回到拆分前的旧行为」，不会丢内容。
_SECTION_HEAD_RE = re.compile(
    r'^\s*(?:#{1,6}\s*)?(?:\d{1,2}\s*[.、)）]\s*)?(?:\*\*)?\s*'
    r'(综合诊断结果|诊断结论|最终诊断|诊断结果|初步判断|可信度|主要依据|'
    r'典型症状对比|症状对比|防治建议|治疗方案|治疗建议|防治措施|用药建议|药剂防治|'
    r'预防措施|预防建议|注意事项|建议补充信息|补充信息|依据参考知识|参考知识)'
    r'\s*(?:\*\*)?\s*[:：]?\s*(.*)$'
)
_TREAT_KEYS = {'防治建议', '治疗方案', '治疗建议', '防治措施', '用药建议', '药剂防治'}
_PREV_KEYS = {'预防措施', '预防建议'}


def _clean_section_lines(lines: List[str]) -> str:
    """去 Markdown 装饰、统一列表符，输出纯文本（前端治疗/预防区按纯文本渲染）。"""
    out: List[str] = []
    for ln in lines:
        if not ln.strip():
            continue
        s = re.sub(r'^(\s*)[-*+]\s+', r'\1• ', ln.rstrip())
        out.append(s.replace('**', '').strip())
    return '\n'.join(out)


def _dedupe_lines(lines: List[str]) -> List[str]:
    """同一措施的重复表述只保留最完整的一条。
    大模型常在编号摘要区写一遍、又在「详细分析」区复述一遍，措辞略有出入。"""
    result: List[str] = []
    index: Dict[str, int] = {}
    for ln in lines:
        key = re.sub(r'[\s•：:，,。.；;、（）()]', '', ln)[:14]
        if not key:
            continue
        if key in index:
            i = index[key]
            if len(ln) > len(result[i]):
                result[i] = ln
        else:
            index[key] = len(result)
            result.append(ln)
    return result


# 模型有时会自作主张追加「详细分析」章节，复述主结构内容，造成结果页冗长
_DETAIL_SECTION_RE = re.compile(
    r'\n#{1,6}[^\n]*详细分析[^\n]*\n[\s\S]*?(?=\n#{1,6}\s*(?:依据参考知识|参考知识|参考来源)|\Z)'
)


def split_diagnosis_sections(text: Optional[str]) -> Dict[str, str]:
    """把综合诊断 Markdown 拆成 final_diagnosis / treatment_advice / prevention_advice。"""
    if not text or not text.strip():
        return {"final_diagnosis": text or "", "treatment_advice": "", "prevention_advice": ""}

    # 先去掉复述性的「详细分析」章节（保留其后的参考知识）
    text = _DETAIL_SECTION_RE.sub('\n', text)

    blocks: List[tuple] = []  # (标题名 | None, 该块全部行)
    cur_key, cur_lines = None, []
    for ln in (text or "").splitlines():
        m = _SECTION_HEAD_RE.match(ln)
        if m:
            if cur_lines:
                blocks.append((cur_key, cur_lines))
            cur_key, cur_lines = m.group(1), [ln]
        else:
            cur_lines.append(ln)
    if cur_lines:
        blocks.append((cur_key, cur_lines))

    treat_lines: List[str] = []
    prev_lines: List[str] = []
    final_lines: List[str] = []
    for key, blk in blocks:
        if key in _TREAT_KEYS:
            treat_lines.extend([_SECTION_HEAD_RE.match(blk[0]).group(2), *blk[1:]])
        elif key in _PREV_KEYS:
            prev_lines.extend([_SECTION_HEAD_RE.match(blk[0]).group(2), *blk[1:]])
        else:
            final_lines.extend(blk)

    treatment = "\n".join(_dedupe_lines([ln for ln in _clean_section_lines(treat_lines).split('\n') if ln]))
    prevention = "\n".join(_dedupe_lines([ln for ln in _clean_section_lines(prev_lines).split('\n') if ln]))
    if not treatment and not prevention:
        return {"final_diagnosis": text, "treatment_advice": "", "prevention_advice": ""}

    final = "\n".join(_renumber_top_level(final_lines)).strip()
    if not final or len(final) < 40:
        # 结构识别异常，回退整篇，避免信息丢失
        final = text.strip()
    return {"final_diagnosis": final, "treatment_advice": treatment, "prevention_advice": prevention}


def _renumber_top_level(lines: List[str]) -> List[str]:
    """治疗/预防段被抽走后，结论里的顶层编号会跳号（1,2,3,4,7,8），重排为连续序号。
    只处理行首无缩进的 `n. ` / `n、` 形式，缩进子项与正文数字不受影响。"""
    out: List[str] = []
    n = 0
    for ln in lines:
        m = re.match(r'^(\d{1,2})(\s*[.、)）]\s+)(.*)$', ln)
        if m:
            n += 1
            out.append(f"{n}{m.group(2)}{m.group(3)}")
        else:
            out.append(ln)
    return out


def generate_diagnosis(
    crop: str,
    symptoms: List[str],
    conditions: str = "",
    medications: str = "",
    retrieved_docs: Optional[List[Dict[str, Any]]] = None,
    image_analysis: str = "",
    candidate_diseases: Optional[List[Dict[str, Any]]] = None,
) -> Optional[str]:
    """生成结构化综合诊断文本。"""
    context = build_rag_context(retrieved_docs or [],
                                max_chars_per_doc=settings.LOCAL_CONTEXT_CHARS if settings.LOCAL_ONLY else None)
    candidates_text = ""
    if candidate_diseases:
        candidates_text = "、".join(
            f"{c.get('name', '')}({float(c.get('confidence', 0)):.0%})" for c in candidate_diseases
        )
    system_prompt = DIAGNOSIS_SYSTEM_PROMPT_TEMPLATE.format(
        context='参考知识在用户消息中提供。',
        symptoms='见用户消息', image_analysis='见用户消息',
    ) + UNTRUSTED_DATA_RULE
    if settings.LOCAL_ONLY:
        system_prompt += "\n请控制在400字以内，保留判断、依据、防治、预防及注意事项各节；依据不足时明确说明，药剂剂量未见于资料时不要补写。"
    user_prompt = (
        f"症状: {'；'.join(symptoms)}\n图片分析: {image_analysis or '无'}\n参考知识: {context}\n"
        f"作物: {crop or '未知'}\n"
        f"环境条件: {conditions or '未知'}\n"
        f"既往用药: {medications or '无'}\n"
        f"候选病虫害: {candidates_text or '无'}\n"
        "请给出综合诊断结果(若信息不足请明确指出并建议补充信息)。"
    )
    answer = _call_llm([{"role": "user", "content": user_prompt}], system_prompt,
                     temperature=0.3, max_tokens=settings.OLLAMA_MAX_TOKENS if settings.LOCAL_ONLY else 2000)
    if answer:
        docs = visible_documents(retrieved_docs or [])
        answer = check_dose_answer(f"{crop} {'；'.join(symptoms)} {medications}", answer, docs)
        answer = format_references(answer, docs)
    return answer
