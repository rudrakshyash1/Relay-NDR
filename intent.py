"""Local character trigram nearest-neighbour classifier for paraphrases.
Low-confidence matches abstain. A prediction can only prompt for more input.
"""

import re
from collections import Counter
from math import sqrt

EXAMPLES = {
    "pay": [
        "send a payment url",
        "can i use my card",
        "digital payment please",
        "cashless payment",
        "paisa link se dena hai",
        "कार्ड से भुगतान",
        "கார்டு மூலம் செலுத்த",
    ],
    "return": [
        "send it back",
        "i did not buy this",
        "this purchase is not mine",
        "ye mera parcel nahi",
        "mujhe ye nahi lena",
        "यह मेरा सामान नहीं है",
        "இது என் பொருள் அல்ல",
    ],
    "address": [
        "i moved to a new house",
        "change where you deliver",
        "wrong building",
        "location update",
        "naya ghar",
        "घर बदल गया",
        "வீடு மாறிவிட்டேன்",
    ],
    "slot": [
        "please try again",
        "reschedule delivery",
        "come another day",
        "change the time",
        "dobara aao",
        "फिर से भेजें",
        "மீண்டும் வாருங்கள்",
    ],
}


def features(s):
    text = " " + re.sub(r"\W+", " ", s.lower()).strip() + " "
    v = Counter(text[i : i + 3] for i in range(len(text) - 2))
    norm = sqrt(sum(x * x for x in v.values())) or 1
    return {k: n / norm for k, n in v.items()}


training = [
    (label, features(t)) for label, phrases in EXAMPLES.items() for t in phrases
]


def predict(s):
    v = features(s)
    score, label = max(
        (sum(v.get(k, 0) * n for k, n in u.items()), label) for label, u in training
    )
    return label if score >= 0.63 else None
