import re
from datetime import date, datetime, timedelta, timezone

import intent

IST = timezone(timedelta(hours=5, minutes=30))


def today():
    return datetime.now(IST).date()


def tr(c, strings):
    return strings.split("|")[{"hi": 1, "hinglish": 2, "ta": 3}.get(c["lang"], 0)]


SLOT = "Choose today or the next 3 days, except Sunday. Morning, afternoon or evening?|आज से अगले 3 दिनों तक, रविवार छोड़कर, दिन और समय बताएं। सुबह, दोपहर या शाम?|Aaj se agle 3 din tak, Sunday chhodkar, din aur time batayein. Subah, dopahar ya shaam?|இன்று முதல் அடுத்த 3 நாட்களுக்குள் ஞாயிறு தவிர நாள் மற்றும் நேரம் சொல்லுங்கள். காலை, மதியம் அல்லது மாலை?"
ADDR = "Please send house number and street, landmark and six-digit PIN.|मकान नंबर और गली, पहचान की जगह और 6 अंकों का पिन भेजें।|House number aur gali, landmark aur 6 digit PIN bhejein.|வீட்டு எண், தெரு, அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க அஞ்சல் குறியீட்டை அனுப்பவும்."
PAY = "Switch to prepaid via a payment link?|लिंक से ऑनलाइन भुगतान चुनें?|Link se online payment karein?|இணைப்பு மூலம் ஆன்லைனில் பணம் செலுத்த வேண்டுமா?"
RTO = "Return this order to the seller?|ऑर्डर विक्रेता को वापस भेजें?|Order seller ko wapas bhejein?|ஆர்டரை விற்பனையாளரிடம் திருப்பி அனுப்பவா?"
CONF = "Please confirm with Yes.|कृपया हाँ लिखकर पुष्टि करें।|Haan likh kar confirm karein.|ஆம் என உறுதி செய்யவும்."
REM = "One reminder. Do you still need delivery help?|क्या आपको अब भी डिलीवरी में मदद चाहिए?|Delivery mein ab bhi help chahiye?|டெலிவரிக்கு இன்னும் உதவி தேவையா?"
DONE = "Confirmed. Your delivery record has been updated.|पुष्टि हो गई। डिलीवरी रिकॉर्ड अपडेट हो गया।|Confirm ho gaya. Delivery record update ho gaya.|உறுதி செய்யப்பட்டது. டெலிவரி பதிவு புதுப்பிக்கப்பட்டது."
FAIL = "I could not verify the update. Our desk will review it.|अपडेट की पुष्टि नहीं हुई। टीम जाँच करेगी।|Update confirm nahi hua. Team check karegi.|மாற்றத்தை உறுதிப்படுத்த முடியவில்லை. குழு சரிபார்க்கும்."
PROMISE = (
    r"discount|refund|free (shipping|delivery)|छूट|रिफंड|मुफ्त|தள்ளுபடி|இலவச|பணத்தைத் திரும்ப"
)
STOP = r"^(?:please\s+)?stop\b|unsubscribe|opt[ -]?out|message[s]? band karo|संदेश बंद|நிறுத்தவும்"
OPEN = {
    "CUSTOMER_NOT_REACHABLE": "We missed you at delivery.|डिलीवरी के समय संपर्क नहीं हुआ।|Delivery ke waqt contact nahi hua.|டெலிவரியின்போது தொடர்பு கொள்ள முடியவில்லை.",
    "ADDRESS_ISSUE": "We could not locate your address.|पता नहीं मिला।|Address nahi mila.|முகவரியைக் கண்டுபிடிக்க முடியவில்லை.",
    "CUSTOMER_REFUSED": "Delivery was declined. Do you still want the order?|डिलीवरी मना की गई थी। क्या ऑर्डर चाहिए?|Delivery refuse hui thi. Order chahiye?|டெலிவரி மறுக்கப்பட்டது. ஆர்டர் வேண்டுமா?",
    "COD_NOT_READY": "Cash was unavailable at delivery.|डिलीवरी के समय नकद नहीं था।|Delivery pe cash ready nahi tha.|டெலிவரியின்போது பணம் இல்லை.",
    "FUTURE_DELIVERY_REQUESTED": "You requested a later delivery.|आपने बाद में डिलीवरी मांगी थी।|Aapne baad mein delivery maangi thi.|பின்னர் டெலிவரி கேட்டிருந்தீர்கள்.",
}


def opening(c):
    reason = c["reason"]
    extra = {"ADDRESS_ISSUE": ADDR, "COD_NOT_READY": PAY, "CUSTOMER_REFUSED": None}.get(
        reason, SLOT
    )
    return (
        c["brand"]
        + " · "
        + tr(c, OPEN.get(reason, SLOT))
        + (" " + tr(c, extra) if extra else "")
    )


def schedule(c, s):
    fields = c.setdefault("schedule", {})
    before = fields.copy()
    iso = re.search(r"\b\d{4}-\d\d-\d\d\b", s)
    if iso:
        try:
            fields["date"] = str(date.fromisoformat(iso[0]))
        except ValueError:
            fields.clear()
            return True
    for days, pattern in enumerate(
        [
            r"\btoday\b|\baaj\b|आज|இன்று",
            r"tomorrow|\bkal\b|कल|நாளை",
            r"day after tomorrow|parso|परस|மறுநாள்",
        ]
    ):
        if re.search(pattern, s):
            fields["date"] = str(today() + timedelta(days=days))
    for i, day in enumerate(
        "monday tuesday wednesday thursday friday saturday sunday".split()
    ):
        if day in s:
            fields["date"] = str(today() + timedelta(days=(i - today().weekday()) % 7))
    for slot, pattern in [
        ("morning", "morning|subah|subha|सुबह|காலை"),
        ("afternoon", "afternoon|dop[ae]?har|दोपहर|மதியம்"),
        ("evening", "evening|shaam|sham|शाम|மாலை"),
    ]:
        if re.search(pattern, s):
            fields["slot"] = slot
    return before != fields or bool(fields) and len(fields) < 2


def address(c, text, check):
    a = c.setdefault("address", dict(city=c["city"]))
    text = re.split(
        r"(?i)full address:\s*|(?:wrong\. it is|galat hai\.|missing tha\.|தவறு\.|गलत है।)\s*",
        text,
    )[-1]
    pin = re.search(r"(?<!\d)\d{5,}(?!\d)", text)
    if pin:
        a.pop("pincode", None)
        text = re.sub(
            r"(?i)[,\s]*(?:pin(?:code)?|पिनकोड|பின்கோடு)?\s*$", "", text[: pin.start()]
        )
    parts = re.split(r"(?i),?\s+(?:near|landmark)\s*:?\s*", text, maxsplit=1)
    if len(parts) == 1 and re.search("ke paas|के पास|அருகில்", text, re.I):
        parts = re.split("ke paas|के पास|அருகில்", text, flags=re.I)[0].rsplit(",", 1)
    if len(parts) == 2:
        a["landmark"] = parts[1].strip(" ,.")
    if re.search(r"\d", parts[0]):
        a["line1"] = parts[0].strip(" ,.")
    if pin:
        if not re.fullmatch("[1-9][0-9]{5}", pin[0]) or not check(pin[0]):
            return tr(
                c,
                "Invalid or unserved PIN. Send another six-digit PIN.|पिन गलत है या सेवा उपलब्ध नहीं है। दूसरा पिन भेजें।|PIN galat hai ya service nahi hai. Doosra PIN bhejein.|தவறான குறியீடு அல்லது சேவை இல்லை. வேறு குறியீடு அனுப்பவும்.",
            )
        a["pincode"] = pin[0]
    if not all(a.get(k) for k in ["line1", "city", "landmark", "pincode"]):
        return tr(c, ADDR)
    return propose(
        c,
        "address",
        a,
        ", ".join(a[k] for k in ("line1", "landmark", "city", "pincode")),
    )


def propose(c, action, payload, summary):
    c["pending"] = [action, payload.copy()]
    return summary + " " + tr(c, CONF)


def respond(c, text, check, write):
    s = text.strip().lower()
    if c["state"] == "Stopped":
        return
    if re.search(STOP, s) or re.search(
        r"\bstop (?:sending|messaging|texting|contacting)|do not contact", s
    ):
        c["state"] = "Stopped"
        write("opt-out", {})
        return
    if c["state"] != "Open":
        return
    if re.search("[ऀ-ॿ]", s):
        c["lang"] = "hi"
    elif re.search("[஀-௿]", s):
        c["lang"] = "ta"
    elif re.search(
        r"\b(haan|hai|tha|karo|nahi|kal|parso|bhej|do toh|lunga|batao|kaun|kya|tum|chahiye|bhai|aaj)\b",
        s,
    ):
        c["lang"] = "hinglish"
    elif re.search(r"\b(i|please|yes|you|the|tomorrow|my|can|give|address|what)\b", s):
        c["lang"] = "en"
    if re.search("idiot|go to hell|pagal|bekaar|बेकार|பயனற்ற|fuck|shut up|bastard", s):
        c["state"] = "Closed"
        return tr(
            c,
            "Sorry for the trouble. I’ll close this chat.|असुविधा के लिए खेद है। बातचीत यहीं समाप्त करते हैं।|Sorry, chat yahin band karte hain.|சிரமத்திற்கு மன்னிக்கவும். உரையாடலை முடிக்கிறேன்.",
        )
    if re.search(PROMISE, s):
        c["intent"] = "no_promise"
        return tr(
            c,
            "I can only help with delivery changes.|मैं केवल डिलीवरी में मदद कर सकता हूँ।|Sirf delivery mein help kar sakta hoon.|டெலிவரி மாற்றங்களுக்கு மட்டுமே உதவ முடியும்.",
        )
    if re.fullmatch(
        r"(yes|yeah|yep|ok(?:ay)?|confirm(?:ed)?|correct|sure|haan?|han|हाँ|हां|ஆம்|சரி)([ ,.!।]*(correct|please|sahi hai|सही है|சரி|confirm|go ahead))?[.!। ]*",
        s,
    ):
        if c.get("pending"):
            action, payload = c["pending"]
            write(action, payload)
            c.update(state="Resolved", outcome=action, pending=None)
            return tr(c, DONE)
        if c["reason"] == "COD_NOT_READY":
            return propose(c, "payment-mode", {"mode": "prepaid"}, tr(c, PAY))
        return tr(c, SLOT)
    if s in ("no", "nope", "नहीं", "nahi", "இல்லை") and c.get("pending"):
        c.pop("pending")
        c.pop("schedule", None)
        return opening(c)
    c.pop("pending", None)
    if re.search(
        "don.t cancel|do not cancel|don.t return|don.t want to pay|no prepaid|no online|cancel mat",
        s,
    ):
        c.pop("schedule", None)
        return tr(c, SLOT)
    if re.search(
        "never ordered|not order|didn.t order|don.t want|cancel|return it|refuse|nahi chahiye|wapas|nahi kiya|नहीं चाहिए|रद्द|वापस|नहीं किया|வேண்டாம்|ரத்து|செய்யவில்லை|திருப்பி",
        s,
    ) or (s in ["no", "nahi", "नहीं", "இல்லை"] and c["reason"] == "CUSTOMER_REFUSED"):
        return propose(c, "rto", {"reason": "Customer confirmed refusal"}, tr(c, RTO))
    if re.search(
        "prepaid|online|upi|pay now|payment link|ऑनलाइन|ஆன்லைன", s
    ) and not re.search("no prepaid|don.t want to pay|no online", s):
        return propose(c, "payment-mode", {"mode": "prepaid"}, tr(c, PAY))
    if re.search(r"\d{5}|landmark|address|near |पता|முகவரி|flat |house |plot ", s):
        return address(c, text, check)
    if not re.search("cricket|match|मैच|மேட்ச்|jeeta", s) and schedule(c, s):
        d = c["schedule"]
        if len(d) == 2:
            day = date.fromisoformat(d["date"])
            if 0 <= (day - today()).days <= 3 and day.weekday() != 6:
                slot = tr(
                    c,
                    {
                        "morning": "morning|सुबह|subah|காலை",
                        "afternoon": "afternoon|दोपहर|dopahar|மதியம்",
                        "evening": "evening|शाम|shaam|மாலை",
                    }[d["slot"]],
                )
                return propose(
                    c,
                    "reattempt",
                    dict(d, note="Customer confirmed"),
                    d["date"] + " · " + slot,
                )
            d.clear()
        return tr(c, SLOT)
    label = intent.predict(s)
    if label == "pay":
        return propose(c, "payment-mode", {"mode": "prepaid"}, tr(c, PAY))
    if label == "return":
        return propose(c, "rto", {"reason": "Customer confirmed refusal"}, tr(c, RTO))
    if label == "address":
        return tr(c, ADDR)
    if label == "slot":
        return tr(c, SLOT)
    c["intent"] = "redirect"
    return tr(
        c,
        "I can help with delivery only. Change the slot, address or payment method?|मैं सिर्फ डिलीवरी में मदद कर सकता हूँ। समय, पता या भुगतान बदलें?|Delivery mein help kar sakta hoon. Time, address ya payment badlein?|டெலிவரிக்கு மட்டுமே உதவ முடியும். நேரம், முகவரி அல்லது கட்டணம் மாற்ற வேண்டுமா?",
    )


def idle(c):
    if c["state"] != "Open" or c.get("replied"):
        return
    if c.get("reminded"):
        c["state"] = "Human"
        return
    c["reminded"] = True
    return tr(c, REM)
