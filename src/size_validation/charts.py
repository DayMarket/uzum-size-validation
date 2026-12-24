"""RU/UZ hints. Never download, echo or execute seller content."""
import html
import re

EXCEPTION = re.compile(r'единый размер|универсальн\w* размер|один размер|one\s*size|free\s*size|'
                       r'растяг|тянетс|эластич|округл|погрешност|cho.zil|elastik|yagona o.lcham', re.I)
TERMS = {
    'chest_circumference': r'груд[ьи]|бюст|\bог\b|ko.krak',
    'underbust_circumference': r'под\s*груд|ko.krak ost',
    'waist_girth': r'тали|\bbel\b',
    'hip_circumference': r'б[её]дер|б[её]дра|bo.ksa|son aylan',
    'foot_length': r'стоп|ступн|oyoq (?:kafti|uzun)',
    'insole_length': r'стельк|patak|taglik',
    'child_growth': r'рост|bo.y',
    'head_circumference': r'голов|bosh',
    'palm_length': r'длин\w* ладон|kaft uzun',
    'palm_circumference': r'обхват ладон|kaft aylan',
    'hand_circumference': r'кист|qo.l aylan',
    'wrist_circumference': r'запяст|bilak',
    'ring_diameter_mm': r'диаметр|diametr',
    'circumference_mm': r'окружност|aylana',
    'body_weight': r'вес|масс|vazn',
    'neckline_diameter': r'горловин|yoqa',
    'belt_width': r'ремн|kamar',
    'inseam_length': r'внутренн|шагов|ichki',
    'outseam_length': r'внешн|наружн|tashqi',
    'garment_length': r'длина изделия|kiyim uzun',
    'sleeve_length_sm': r'рукав|yeng',
    'boot_shaft_circumference': r'голенищ|etik qo.nj',
    'bracelet_length': r'браслет|bilaguzuk',
    'jewelry_length': r'длин|uzun',
    'jewelry_width': r'ширин|keng',
}


def chart_hint(raw, sem, sizes):
    media = re.search(r'<(?:img|a)\b|https?://',raw,re.I)
    text = re.sub(r'https?://\S+|<[^>]+>', ' ',html.unescape(raw)).strip()
    text = re.sub(r'\b(ОТ|ОБ)\b',lambda m:'талия' if m[1]=='ОТ' else 'бедра',text).lower()
    if not text:
        return 'Сверить изображение или ссылку' if media else 'Пустая таблица'
    if sem == 'chest_circumference':
        text = re.sub(r'под\s*груд\w*|ko.krak ost\w*','',text)
    if sem in TERMS and re.search(TERMS[sem],text) and re.search(r'\d',text):
        return 'Сверить мерку в тексте'
    if any(re.search(pattern,text) for pattern in TERMS.values()):
        return 'В тексте указаны другие параметры'
    if media:
        return 'Сверить изображение или ссылку'
    tokens = set(re.findall(r'\d+(?:[.,]\d+)?',text))
    if tokens and tokens <= sizes:
        return 'Числа совпадают с размерной шкалой SKU'
    if re.search(r'размер|o.lcham|size|\b(?:xs|s|m|l|x+l)\b',text):
        return 'Обозначения размеров без явной мерки'
    return 'Содержание таблицы неоднозначно'


def inspect(rows,sem,sizes):
    hints = set()
    exception = False
    for row in rows:
        value = row.get('value') or {}
        if not isinstance(value,dict):
            hints.add('Неизвестная структура таблицы')
            continue
        for lang in ('ru','uz'):
            raw = value.get(lang)
            if isinstance(raw,str) and raw:
                hints.add(lang.upper()+' — '+chart_hint(raw,sem,sizes))
                exception |= bool(EXCEPTION.search(html.unescape(re.sub('<[^>]+>', ' ',raw))))
    return sorted(hints),exception
