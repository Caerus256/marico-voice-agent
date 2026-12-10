"""Shared speech formatting and exact quantity bindings, independent of reply language."""
import re

# Populated from the existing language speech vocabulary below.
UNIT_WORDS = {'English': 'pieces', 'Hindi': 'पीस', 'Telugu': 'పీసులు', 'Tamil': 'பீஸ்கள்', 'Kannada': 'ಪೀಸ್', 'Malayalam': 'എണ്ണം', 'Marathi': 'नग', 'Gujarati': 'પીસ', 'Bengali': 'পিস', 'Odia': 'ପିସ୍', 'Assamese': 'টা', 'Punjabi': 'ਪੀਸ'}
CURRENCY_WORDS = {'English': 'rupees', 'Hindi': 'रुपये', 'Telugu': 'రూపాయలు', 'Tamil': 'ரூபாய்', 'Kannada': 'ರೂಪಾಯಿ', 'Malayalam': 'രൂപ', 'Marathi': 'रुपये', 'Gujarati': 'રૂપિયા', 'Bengali': 'টাকা', 'Odia': 'ଟଙ୍କା', 'Assamese': 'টকা', 'Punjabi': 'ਰੁਪਏ'}
COUNT_WORDS = {'bottles', 'piece', 'नग', 'pees', 'টি', 'nags', 'packet', 'bottle', 'jars', 'pack', 'packets', 'pieces', 'பீஸ்கள்', 'పీసులు', 'ପିସ୍', 'tube', 'nag', 'పీస్', 'यूनिट', 'ପିସ', 'ennam', 'पीसेस', 'ಪೀಸ್', 'pcs', 'sachet', 'pc', 'ti', 'പീസുകൾ', 'എണ്ണം', 'পিস', 'यूनिट्स', 'jar', 'nug', 'sachets', 'पीस', 'பீஸ்', 'pouch', 'ਪੀਸ', 'పీసు', 'unit', 'ta', 'પીસ', 'packs', 'pouches', 'pis', 'units', 'টা', 'పీసుల', 'പീസ്', 'tubes'}


PER_UNIT_WORDS = {
    "Hindi": {"ml": "प्रति मिलीलीटर", "g": "प्रति ग्राम"},
    "Telugu": {"ml": "ప్రతి మిల్లీలీటర్‌కు", "g": "ప్రతి గ్రాముకు"},
    "Tamil": {"ml": "ஒரு மில்லிலிட்டருக்கு", "g": "ஒரு கிராமுக்கு"},
    "Kannada": {"ml": "ಪ್ರತಿ ಮಿಲಿಲೀಟರ್‌ಗೆ", "g": "ಪ್ರತಿ ಗ್ರಾಂಗೆ"},
    "Malayalam": {"ml": "ഒരു മില്ലിലിറ്ററിന്", "g": "ഒരു ഗ്രാമിന്"},
    "Marathi": {"ml": "प्रति मिलिलिटर", "g": "प्रति ग्रॅम"},
    "Gujarati": {"ml": "પ્રતિ મિલિલિટર", "g": "પ્રતિ ગ્રામ"},
    "Bengali": {"ml": "প্রতি মিলিলিটারে", "g": "প্রতি গ্রামে"},
    "Odia": {"ml": "ପ୍ରତି ମିଲିଲିଟର ପାଇଁ", "g": "ପ୍ରତି ଗ୍ରାମ ପାଇଁ"},
    "Assamese": {"ml": "প্ৰতি মিলিলিটাৰত", "g": "প্ৰতি গ্ৰামত"},
    "Punjabi": {"ml": "ਪ੍ਰਤੀ ਮਿਲੀਲੀਟਰ", "g": "ਪ੍ਰਤੀ ਗ੍ਰਾਮ"},
}


def natural_order_time(days: int) -> str:
    days = max(0, int(days))
    if days == 0:
        return "earlier today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return "a few days ago"
    for upper, phrase in [(12, "about a week ago"), (20, "about two weeks ago"),
                          (35, "about a month ago"), (50, "about a month and a half ago"),
                          (75, "about two months ago")]:
        if days <= upper:
            return phrase
    if days < 330:
        return f"about {round(days / 30)} months ago"
    years = max(1, round(days / 365))
    return "about a year ago" if years == 1 else f"about {years} years ago"


def natural_order_span(days_list) -> str:
    """One honest elapsed-time phrase for several history lines (e.g. 'about 4 to 6 weeks ago')."""
    days = sorted(max(0, int(d)) for d in days_list) or [0]
    low, high = days[0], days[-1]
    if natural_order_time(low) == natural_order_time(high):
        return natural_order_time(high)
    if high < 14:
        return f"about {low} to {high} days ago"
    if high < 75:
        low_w, high_w = max(1, round(low / 7)), max(1, round(high / 7))
        return natural_order_time(high) if low_w == high_w else f"about {low_w} to {high_w} weeks ago"
    low_m, high_m = max(1, round(low / 30)), max(1, round(high / 30))
    return natural_order_time(high) if low_m == high_m else f"about {low_m} to {high_m} months ago"


def format_money(value) -> str:
    amount = f"{float(value):,.2f}"
    return amount[:-3] if amount.endswith(".00") else amount


def natural_cart_line(item, language="English") -> str:
    unit = ("piece of" if item["quantity_units"] == 1 else "pieces of") if language == "English" else UNIT_WORDS.get(language, "pieces of")
    return f"{item['quantity_units']} {unit} {item['product_name']} {item['pack_size']}"


def clean_spoken_reply(text, language, products=()):
    text = re.sub(r"(?m)^\s*(?:[-•]+|\d+[.)])\s+", "", text or "")
    text = re.sub(r"[*_`#]+", "", text)
    if language == "Telugu":
        text = text.replace("చెప్పమంటావా", "చెప్పమంటారా").replace("పంపమంటావా", "పంపమంటారా")
    text = re.sub(r"[—–]+", ", ", text)
    text = re.sub(r"(?<=[A-Za-z])[-‐‑](?=[^\W\d_\x00-\x7f])", " ", text)
    for product in sorted(products, key=lambda p:len(p.product_name+p.pack_size), reverse=True):
        name = f"{product.product_name} {product.pack_size}"
        unit = "pieces of" if language == "English" else UNIT_WORDS.get(language, "pieces of")
        text = re.sub(re.escape(name) + r"\s*(?:x|×|:)\s*(\d+)(?!\d|\.\d)",
                      lambda m:f"{m[1]} {unit} {name}", text, flags=re.I)
    currency = CURRENCY_WORDS.get(language, "rupees")
    text = re.sub(r"(?:₹|\bRs\.?\s*|\bINR\s*)(\d+(?:,\d{2,3})*(?:\.\d+)?)",
                  lambda m:f"{format_money(m[1].replace(',', ''))} {currency}", text, flags=re.I)
    return re.sub(r"[ \t]+", " ", text).strip()


def natural_line_bindings(text, items):
    """A quantity cannot be borrowed from a neighbouring SKU or from the bill."""
    text = re.sub(r"\s+", " ", text).casefold()
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    units = "(?:" + "|".join(re.escape(w) for w in sorted(COUNT_WORDS, key=len, reverse=True)) + ")"
    names = [f"{i['product_name']} {i['pack_size']}".casefold() for i in items]
    prefix_owners = {}
    prefixes = []
    for index, name in enumerate(names):
        found = list(re.finditer(r"(?<![\d.])(?P<qty>\d+)\s*" + units + r"(?:\s+of)?\s+" + re.escape(name), text))
        found.extend(re.finditer(r"(?<![\d.])(?P<qty>\d+)\s+" + re.escape(name) + r"\s*" + units + r"(?!\w)", text))
        prefixes.append(found)
        for match in found:
            prefix_owners[match.span('qty')] = index
    for index, item in enumerate(items):
        quantity, name = str(item['quantity_units']), re.escape(names[index])
        if any(m['qty'] == quantity for m in prefixes[index]):
            continue
        if re.search(name + r"\s*(?:x|×|:)\s*" + quantity + r"(?!\d|\.\d)", text):
            continue  # old stored readbacks remain verifiable; new output never uses this form
        suffixes = re.finditer(name + r"(?P<gap>[^\d.!?;:\n]{0,24})(?P<qty>" + quantity + r")(?!\d|\.\d)\s*" + units + r"(?!\w)", text)
        if not any(prefix_owners.get(m.span('qty'), index) == index
                   and not any(other in m['gap'] for j, other in enumerate(names) if j != index)
                   for m in suffixes):
            return False
    return True
