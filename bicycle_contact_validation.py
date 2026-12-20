"""Offline, country-aware contact parsing for opt-in delivery flows. No identity writes."""
import re
import unicodedata
import phonenumbers as phones

PHONE_LABEL = re.compile(r'whats\s*app|mobile|phone|telephone|contact|emergency|දුරකථන|අංක|හදිසි|தொலைபேசி|கைபேசி|அவசர',re.I)
NOT_PHONE = re.compile(r'\b(?:order|invoice|tracking|price|rs|lkr|address|road|street)\b|මිල|ලිපිනය|රුපියල්|விலை|முகவரி|ඇණවුම්|ඇනවුම්|ஆர்டர்',re.I)


def normalized(value):
    text=unicodedata.normalize('NFKC',str(value or ''))
    return ''.join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)


def parse(raw):
    """Return every valid unique phone, plus an actionable error; never join fragments.

    A number needs an explicit international prefix, 94, or Sri Lankan 0 prefix.
    Matcher is used for segmentation only; original labels never become identity.
    """
    if not isinstance(raw,str) or len(raw)>2000:return [],'too_long'
    found=[];invalid=False;ambiguous=False
    for part in re.split(r'[\n,;]+',normalized(raw)):
        if NOT_PHONE.search(part) and not PHONE_LABEL.search(part):
            if re.search(r'\d',part):ambiguous=True
            continue
        part=re.sub(r'(?<!\d)00\s*(?=\d)', '+', part)
        # POSSIBLE finds malformed numbering-plan entries so they can be explained.
        matches=list(phones.PhoneNumberMatcher(part,'LK',leniency=phones.Leniency.POSSIBLE))
        spans=[]
        for match in matches:
            spans.append((match.start,match.end))
            before=part[:match.start]
            negative=list(NOT_PHONE.finditer(before));positive=list(PHONE_LABEL.finditer(before))
            if negative and (not positive or negative[-1].start()>positive[-1].start()):ambiguous=True;continue
            digits=re.sub(r'\D','',match.raw_string)
            explicit=match.raw_string.lstrip().startswith('+') or (digits.startswith('0') and len(digits)==10) or (digits.startswith('94') and len(digits)==11)
            if not explicit:ambiguous=True;continue
            if match.number.extension or not phones.is_valid_number(match.number):invalid=True;continue
            value=phones.format_number(match.number,phones.PhoneNumberFormat.E164)
            if value not in found:found.append(value)
        remainder=part
        for start,end in reversed(spans):remainder=remainder[:start]+' '+remainder[end:]
        if re.search(r'\d',remainder):invalid=True
    return found, 'ambiguous' if ambiguous else 'invalid' if invalid else '' if found else 'missing'


def local_delivery(value):
    """Keep the existing Sri Lankan mobile-only courier/order requirement."""
    try:
        number=phones.parse(value,None)
        return phones.is_valid_number(number) and number.country_code==94 and phones.number_type(number) in (phones.PhoneNumberType.MOBILE,phones.PhoneNumberType.FIXED_LINE_OR_MOBILE)
    except (phones.NumberParseException,TypeError):return False


def person(raw):
    if not isinstance(raw,str):return None,'invalid'
    value=unicodedata.normalize('NFC',raw).strip().lstrip('.,:;•*- ').strip()
    if not 2<=len(value)<=100 or any(unicodedata.category(c) in {'Cc','Cf'} and c not in '\u200c\u200d' for c in value):return None,'invalid'
    if not any(c.isalpha() for c in value):return None,'invalid'
    if re.search(r'\d|https?://|@|[<>/]',value):return None,'address_or_phone'
    if re.search(r'emergency|contact|whats\s*app|call\s+(?:me|this)|හදිස|අමතන්න|කතා\s*කරන්න|දුරකථන|என்னை\s*அழை|அவசர|தொலைபேசி|தொடர்பு|அழைக்கவும்|\b(?:road|street|address|mawatha)\b|ලිපිනය|முகவரி',value,re.I):return None,'instruction'
    if re.search(r'\b(?:please\s+(?:call|send|deliver)|(?:i|we)\s+(?:will|am|are|have|want|need)|can\s+you|call\s+my)\b|(?:^|\s)(?:පාර|මාවත|වීදිය|தெரு|வீதி)(?:\s|$)',value,re.I):return None,'instruction'
    if value.casefold().strip('.!?') in {'yes','no','ok','okay','thanks','thank you','hello','hi','හරි','ඔව්','නැහැ','ස්තූතියි','சரி','ஆம்','இல்லை'}:return None,'response'
    if any(not(c.isalpha() or unicodedata.category(c).startswith('M') or c in " .'-’\u200c\u200d") for c in value):return value,'confirm'
    if len(value.split())>6:return value,'confirm'
    return ' '.join(value.split()),''


def address(raw):
    if not isinstance(raw,str):return None
    value=raw.replace('\r\n','\n').replace('\r','\n').strip()
    if not 10<=len(value)<=350 or any(unicodedata.category(c) in {'Cc','Cf'} and c not in '\n\t\u200c\u200d' for c in value):return None
    if not any(c.isalpha() for c in value) or value.casefold() in {'not available','send it please','same as above'}:return None
    if PHONE_LABEL.search(value) and not re.search(r'road|street|mawatha|පාර|වීදිය|வீதி|தெரு',value,re.I):return None
    if len(value.split())<3 or re.search(r'https?://|[<>]',value):return None
    return value


def city(raw):
    if not isinstance(raw,str):return None
    value=' '.join(raw.split())
    if not 2<=len(value)<=120 or not any(c.isalpha() for c in value) or re.search(r'\d|https?://|[<>@]',value):return None
    if any(unicodedata.category(c) in {'Cc','Cf'} and c not in '\u200c\u200d' for c in value):return None
    return value

# Conservative suggestions only: a complete final address component, never geocoding.
# No unknown place is inferred and every suggestion needs customer confirmation.
CITY_ALIASES=('Colombo','කොළඹ','கொழும்பு','Gampaha','ගම්පහ','கம்பஹா','Kandy','මහනුවර','கண்டி',
              'Galle','ගාල්ල','காலி','Matara','මාතර','மாத்தறை','Jaffna','යාපනය','யாழ்ப்பாணம்',
              'Negombo','මීගමුව','நீர்கொழும்பு','Kurunegala','කුරුණෑගල','குருநாகல்')


def suggest_city(value):
    last=re.split(r'[,\n]',value or '')[-1].strip().rstrip('.')
    for value in CITY_ALIASES:
        suffix=r'(?:\s+(?:0?[1-9]|1[0-5]))?' if value in {'Colombo','කොළඹ','கொழும்பு'} else ''
        if re.search(r'(?<!\w)'+re.escape(value)+suffix+r'$',last,re.I):return value
    return None
