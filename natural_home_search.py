"""Parse a short housing query into a fixed set of database filters."""
import json
import re
import unicodedata
from decimal import Decimal
from urllib.request import HTTPRedirectHandler, Request, build_opener


RADII = (500, 1000, 2000, 3000)
MAX_QUESTION = 160
FILTER_FIELDS = ('q', 'bank_radius', 'atm_radius', 'price_min', 'price_max')
METRES = r'([0-9]+(?:\.[0-9]+)?|[一二两三半])(公里|千米|km|米|m)'
FACILITIES = r'(银行(?:网点)?(?:和ATM)?|ATM(?:和银行(?:网点)?)?)'
AMOUNT = r'([0-9]+(?:\.[0-9]+)?)(万?)'
PRICE_LABEL = r'(?:官方)?(?:历史)?参考价'
PRICE_UPPER = r'(?:不超过|不高于|最多|至多|<=|≤)'
PRICE_LOWER = r'(?:不少于|不低于|至少|>=|≥)'
CLARIFY = '请写清小区名称、银行或 ATM 的距离，或 2021 年历史参考价范围。也可以用下方筛选。'


def normalize(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value)).upper()


def validate_conditions(values):
    if not isinstance(values, dict) or set(values) - {*FILTER_FIELDS, 'needs_clarification'}:
        raise ValueError(CLARIFY)
    if values.get('needs_clarification', False) is not False:
        raise ValueError(CLARIFY)
    clean = {}
    for key in FILTER_FIELDS:
        value = values.get(key)
        if value is None or value == '':
            continue
        if key == 'q':
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 60:
                raise ValueError(CLARIFY)
            clean[key] = value.strip()
        elif type(value) is int and (value in RADII if key.endswith('_radius') else 0 < value <= 9999999):
            clean[key] = value
        else:
            raise ValueError(CLARIFY)
    if not clean:
        raise ValueError(CLARIFY)
    if clean.get('price_min', 0) > clean.get('price_max', 9999999):
        raise ValueError('参考价下限大于上限，请修改后再试。')
    return clean


def nearby_query(question):
    return bool(re.fullmatch(r'.+附近(?:的小区|小区)?[。?!]*', normalize(question)))


def parse_local(question, known_names=()):
    if nearby_query(question):
        raise ValueError('要按名称查找，请只输入小区名。要查看附近小区，请到「探索周边」选择中心小区和距离。')
    text = normalize(question)
    text = re.sub(r'(?<=\d),(?=\d{3}(?:\D|$))', '', text)
    text = re.sub(r'^(?:请帮我找|帮我找|我想找|请查找|查找|找一下|找)', '', text)
    text = re.sub(r'(?:的小区)?[。?？!！]*$', '', text)
    parts = re.split(r'(?:[,、;。]|并且|而且|同时|且)+', text)
    conditions = {}
    for part in parts:
        near = re.fullmatch(METRES + r'内(?:至少)?有' + FACILITIES, part, re.I)
        if near:
            amount, unit, kind = near.groups()
            value = Decimal({'一':'1','二':'2','两':'2','三':'3','半':'0.5'}.get(amount, amount))
            distance = value * (1000 if unit.lower() in ('公里','千米','km') else 1)
            if distance not in RADII:
                raise ValueError('可选距离为 500 米、1 公里、2 公里或 3 公里。')
            if '银行' in kind:
                conditions['bank_radius'] = min(int(distance), conditions.get('bank_radius', 3000))
            if 'ATM' in kind:
                conditions['atm_radius'] = min(int(distance), conditions.get('atm_radius', 3000))
            continue
        limits = re.fullmatch(PRICE_LABEL + AMOUNT + r'(?:到|至|~|-)' + AMOUNT + r'(?:元(?:/M2|/平方米)?)?', part)
        if limits:
            first, first_unit, last, last_unit = limits.groups()
            if first_unit != last_unit:
                raise ValueError('请给范围两端都写单位，例如 5 万到 6 万。')
            conditions['price_min'] = max(price_amount(first, first_unit), conditions.get('price_min', 1))
            conditions['price_max'] = min(price_amount(last, last_unit), conditions.get('price_max', 9999999))
            continue
        for key, bound in (('price_min', PRICE_LOWER), ('price_max', PRICE_UPPER)):
            price = re.fullmatch(PRICE_LABEL + bound + AMOUNT + r'(?:元(?:/M2|/平方米)?)?', part)
            if price:
                value = price_amount(*price.groups())
                conditions[key] = (max(value, conditions.get(key, 1)) if key == 'price_min'
                                   else min(value, conditions.get(key, 9999999)))
                break
        else:
            explicit = re.fullmatch(r'小区名称[:为是]([^,、;]{1,60})', part)
            if explicit or part and any(part in normalize(name) for name in known_names):
                if 'q' in conditions:
                    raise ValueError('请一次查询一个小区名称。')
                conditions['q'] = explicit[1] if explicit else part
            else:
                raise ValueError(CLARIFY)
    return validate_conditions(conditions)


def check_model_conditions(question, values, names):
    """Keep the model from silently dropping or inventing supported constraints."""
    text = normalize(question)
    if (('参考价' in text) != bool({'price_min', 'price_max'} & values.keys())
            or re.search(r'(?<!参考)价格|现价|市价|房价|挂牌价|小学排名|没有银行|没有ATM|银行或ATM|ATM或银行', text)
            or re.search(r'参考价[0-9.]+万(?:到|至|~|-)[0-9.]+(?![0-9.万])', text)):
        raise ValueError(CLARIFY)
    try:
        local = parse_local(question, names)
    except ValueError:
        return values
    if local != values:
        raise ValueError(CLARIFY)
    return values


def price_amount(value, unit):
    amount = Decimal(value) * (10000 if unit else 1)
    if amount != amount.to_integral_value() or not 0 < amount <= 9999999:
        raise ValueError('参考价请输入有效的整数金额。')
    return int(amount)


SYSTEM_PROMPT = """将中文小区查询提取为 json，键仅限 q, bank_radius, atm_radius, price_min, price_max。
q 只能是用户输入的小区名；银行/独立ATM存在条件用各自直线半径，距离只能是500、1000、2000、3000米。
价格仅支持用户明确请求的历史参考价，换算为元/平方米整数，上下限为包含关系，缺少的字段不输出。
含其他配套、实时价格、未知距离、多个名称、排除条件、任一条件歧义或不支持、无有效条件时只返回 {"needs_clarification":true}。
仅写“价格”不算参考价。参考价5万至6万应输出 {"price_min":50000,"price_max":60000}。同一设施多个距离取最小值。不要补写条件，不要回答问题，不要输出库存、价格、评论或个人资料。示例：3公里内有ATM，1公里内有银行，参考价不超过5万 → {"atm_radius":3000,"bank_radius":1000,"price_max":50000}。"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_deepseek(question, api_key):
    payload = {'model': 'deepseek-flash', 'thinking': {'type': 'disabled'}, 'max_tokens': 240,
               'response_format': {'type': 'json_object'},
               'messages': [{'role': 'system', 'content': SYSTEM_PROMPT}, {'role': 'user', 'content': question}]}
    request = Request('https://api.deepseek.com/chat/completions', json.dumps(payload).encode('utf-8'),
                      {'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'})
    with build_opener(NoRedirect()).open(request, timeout=7) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('解析响应过长')
    choice = json.loads(raw)['choices'][0]
    if not isinstance(choice, dict) or choice.get('finish_reason') != 'stop':
        raise ValueError('解析结果不完整')
    values = validate_conditions(json.loads(choice['message']['content']))
    if values.get('q') and normalize(values['q']) not in normalize(question):
        raise ValueError(CLARIFY)
    return values
