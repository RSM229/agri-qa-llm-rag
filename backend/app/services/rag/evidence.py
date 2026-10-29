"""Evidence gates for explicitly requested years and pesticide doses."""
import re

_NUMBER = r'(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万半]+)'
DOSE_VALUE = re.compile(
    _NUMBER + r'(?:\s*[-—~～至]\s*' + _NUMBER + r')?\s*'
    r'(?:毫升|千克|公斤|毫克|微克|克|斤|倍液|倍|升|袋|瓶|ml\b|kg\b|mg\b|g\b|l\b|ppm\b|%)'
    r'|' + _NUMBER + r'\s*[:：/]\s*' + _NUMBER, re.I)
DOSE_QUESTION = re.compile(r'剂量|用量|药量|稀释|倍液|兑.{0,12}水|几毫升|多少毫升|多少克|几克|(?:用|加|放)多少')
DOSE_INSUFFICIENT = '知识库中暂无充分依据确定该产品的具体用药剂量或兑水比例。请提供产品名称、有效成分含量、剂型及标签用量；目前不能给出具体数值。'


def source_years(metadata):
    year = metadata.get('applicable_year') or metadata.get('source_year')
    if year:
        return {str(year)}
    # A filename/title's year is source context; body mentions can refer to other years.
    title_years = set(re.findall(r'((?:19|20)\d{2})年', str(metadata.get('title') or '')))
    if title_years:
        return title_years
    # Publication date is source time, never an assertion of current applicability.
    return set(re.findall(r'(?:19|20)\d{2}', str(metadata.get('published_date') or '')))


def dose_evidence(query, docs):
    name_query = query
    for doc in docs:
        for key in ('title', 'pest_disease', 'crop'):
            value = doc.get(key) or ''
            if value:
                name_query = name_query.replace(value, '')
    product = re.search(r'([\u4e00-\u9fff·]{2,})(?=兑|的(?:剂量|用量)|(?:剂量|用量))', name_query)
    if not product:
        return []
    product = product.group(1)
    return [sentence for doc in docs for sentence in re.split(r'[。；\n]', doc.get('text', ''))
            if product in sentence and any(not value.endswith('%') for value in DOSE_VALUE.findall(sentence))]


def evidence_reply(query, docs):
    years = set(re.findall(r'(?:19|20)\d{2}', query))
    if years and not any(source_years(doc) & years for doc in docs):
        return '知识库中暂无充分依据回答指定的' + '、'.join(sorted(years)) + '年资料问题，不能用其他年份资料代替。请提供对应年份的方案或调整查询年份。'
    if DOSE_QUESTION.search(query) and not dose_evidence(query, docs):
        return DOSE_INSUFFICIENT
    if re.search(r'发黄|黄叶|萎蔫|卷叶', query) and re.search(r'确定|什么病|诊断|判断', query):
        return '目前依据不足，不能仅凭这些症状确定具体病虫害。请补充作物、生育期、受害部位、症状出现时间与扩展情况，以及近期天气和用药情况；如有病斑，请提供清晰图片。'
    if not docs and re.search(r'症状|发黄|病斑|枯萎|萎蔫|卷叶', query):
        return '知识库中暂无充分依据解释这些症状。请补充作物、生育期、受害部位、症状出现时间，以及近期天气和用药情况，便于进一步核实。'
    return None


def _normalize_dose(token: str) -> str:
    """统一剂量表述的等价写法，避免同一剂量因 '倍液'/'倍' 或大小写差异被误判为越界。

    仅做单位别名归一：'倍液' 与 '倍'、'ml/mL/ML'、'kg/KG'、'g/G' 视为同一单位；
    不改变任何数值，因此不会放过真正编造的不同数值剂量（安全语义不变）。
    """
    t = token.replace("倍液", "倍")
    t = re.sub(r"ml", "ml", t, flags=re.I)
    t = re.sub(r"kg", "kg", t, flags=re.I)
    t = re.sub(r"\bg", "g", t, flags=re.I)
    return t


def check_dose_answer(query, answer, docs):
    if not answer or not DOSE_VALUE.search(answer):
        return answer
    def normalize(sentence):
        sentence = re.sub(r'\[\d+\]|[*#]|^\s*[-•]\s*', '', sentence)
        return _normalize_dose(re.sub(r'\s+', '', sentence)).strip('：:，,')
    # A matching number alone cannot establish the product, denominator or use.
    supported = [normalize(sentence) for sentence in dose_evidence(query, docs)]
    emitted = [normalize(sentence) for sentence in re.split(r'[。；\n]', answer)
               if DOSE_VALUE.search(sentence)]
    return DOSE_INSUFFICIENT if any(sentence not in supported for sentence in emitted) else answer
