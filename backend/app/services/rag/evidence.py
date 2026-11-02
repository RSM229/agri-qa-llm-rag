"""Evidence gates for explicitly requested years and pesticide doses."""
import re

_NUMBER = r'(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万半]+)'
DOSE_VALUE = re.compile(
    _NUMBER + r'(?:\s*[-—~～至]\s*' + _NUMBER + r')?\s*'
    r'(?:毫升|千克|公斤|毫克|微克|克|斤|倍液|倍|升|袋|瓶|ml\b|kg\b|mg\b|g\b|l\b|ppm\b|%)'
    r'|' + _NUMBER + r'\s*[:：/]\s*' + _NUMBER, re.I)
DOSE_QUESTION = re.compile(r'剂量|用量|药量|稀释|倍液|兑.{0,12}水|几毫升|多少毫升|多少克|几克|(?:用|加|放)多少')
DOSE_INSUFFICIENT = '知识库中暂无充分依据确定该产品的具体用药剂量或兑水比例。请提供产品名称、有效成分含量、剂型及标签用量；目前不能给出具体数值。'
# 施用基准限定词：同一数值配不同基准（每亩 vs 每株、拌种 vs 灌根）不是同一主张。
# 只收「基准」类词；喷雾/泼浇/叶面喷等施用动词模型改写时常自行补上，纳入会造成误杀。
DOSE_QUALIFIER = re.compile(r'每(?:亩|株|次|桶|袋|包|平方米|公顷|公斤种子|升水|斤水)|拌种|浸种|灌根')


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


def _dose_product(query, docs):
    """从提问中定位被问的产品名；定位不到返回 None（调用方按无依据处理）。"""
    name_query = query
    for doc in docs:
        for key in ('title', 'pest_disease', 'crop'):
            value = doc.get(key) or ''
            if value:
                name_query = name_query.replace(value, '')
    product = re.search(r'([\u4e00-\u9fff·]{2,})(?=兑|的(?:剂量|用量)|(?:剂量|用量))', name_query)
    return product.group(1) if product else None


def dose_evidence(query, docs):
    product = _dose_product(query, docs)
    if not product:
        return []
    return sentences_with_product(product, docs)


def sentences_with_product(product, docs):
    """资料中同时提到该产品且含非百分比剂量值的句子（百分比是阈值/浓度，非用量）。"""
    return [sentence for doc in docs for sentence in re.split(r'[。；\n]', doc.get('text', ''))
            if product in sentence
            and any(not value.endswith('%') for value in DOSE_VALUE.findall(sentence))]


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


_UNIT_ALIASES = (('ml', '毫升'), ('kg', '公斤'), ('mg', '毫克'), ('ppm', 'ppm'),
                 ('l', '升'), ('g', '克'))


def _normalize_dose(token: str) -> str:
    """统一剂量表述的等价写法，避免同一剂量因单位别名/大小写差异被误判为越界。

    归一范围：'倍液'→'倍'；英文单位小写化后映射到中文（ml→毫升、kg→公斤、
    mg→毫克、l→升、g→克），因此资料写「30毫升」而模型写「30mL」可判为同一剂量。
    映射顺序按长单位优先（kg/mg/ml 先于 g/l），避免 'kg' 被拆成 'k'+'克'。
    **不改变任何数值**，因此不会放过真正编造的不同数值剂量（安全语义不变）：
    「30公斤」与「15公斤」、「30克」与「30斤」归一后仍不相等，照样拒绝。
    """
    t = token.replace("倍液", "倍").lower()
    for source, target in _UNIT_ALIASES:
        t = t.replace(source, target)
    return t


def _dose_features(sentence: str):
    """抽取一句中的剂量数值集合与施用限定集合，供结构化比对（不做整句相等）。"""
    clean = re.sub(r'\s+', '', sentence)
    values = {_normalize_dose(v) for v in DOSE_VALUE.findall(clean)}
    return values, set(DOSE_QUALIFIER.findall(clean))


def check_dose_answer(query, answer, docs):
    """模型给出的每个剂量句都必须能在资料中找到同产品、同数值、同用途的依据。

    判定采用三要素结构化比对而非整句相等：
      1) 产品 —— 提问定位到的产品名必须出现在该输出句中（防止借用别产品的数值）；
      2) 数值 —— 该句的剂量数值必须全部出现在同一条证据句里（防止改数值/改分母/编比例）；
      3) 用途 —— 该句的施用限定（每亩/每株/喷雾…）必须是证据句限定的子集（防止换用途）。
    整句相等会误杀一切合法改写（加"建议使用"、省"喷雾"、换语序），使知识库有答案也答不出。
    """
    if not answer or not DOSE_VALUE.search(answer):
        return answer
    product = _dose_product(query, docs)
    # 定位不到被问产品，或资料中查无该产品剂量：一律按无依据处理（保守拒绝）。
    evidence = sentences_with_product(product, docs) if product else []
    if not evidence:
        return DOSE_INSUFFICIENT

    supported = [_dose_features(sentence) for sentence in evidence]
    for sentence in re.split(r'[。；\n]', answer):
        if not DOSE_VALUE.search(sentence):
            continue
        clean = re.sub(r'\s+', '', sentence)
        if product not in clean:
            return DOSE_INSUFFICIENT
        values, quals = _dose_features(clean)
        if not any(values <= ev_values and quals <= ev_quals for ev_values, ev_quals in supported):
            return DOSE_INSUFFICIENT
    return answer
