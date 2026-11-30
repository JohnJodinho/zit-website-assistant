from __future__ import annotations

import json

INTENT_LABELS = {
    "contact": "contact information, phone number, email, WhatsApp, or speaking to a human agent",
    "apply": "how to apply for admission, enrol, or register for a course or programme",
    "scholarship": "scholarships, sponsorship, financial aid, tuition grants, or funding",
    "fee": "course fees, tuition cost, pricing, or how much a programme costs",
    "duration": "course duration, how long a programme takes in weeks or months",
    "requirements": "admission requirements, qualifications, or eligibility criteria",
    "list_courses": "listing available courses, programmes, or subjects offered",
    "compare": "comparing two or more courses or programmes against each other",
}

SAMPLE_RESULTS = (
    {
        "query": "How much is the data analytics course?",
        "scores": {
            "fee": 0.0882,
            "list_courses": 0.0165,
            "duration": 0.0153,
            "apply": 0.0132,
            "scholarship": 0.0074,
            "compare": 0.0065,
            "requirements": 0.0030,
            "contact": 0.0020,
        },
    },
    {
        "query": (
            "Hello, how can I apply for Physics and what's the fee? "
            "Also what CS courses do you have?"
        ),
        "scores": {
            "apply": 0.1732,
            "fee": 0.1362,
            "list_courses": 0.0839,
            "requirements": 0.0638,
            "contact": 0.0417,
            "scholarship": 0.0358,
            "duration": 0.0297,
            "compare": 0.0191,
        },
    },
    {
        "query": "When does registration close for the next cohort?",
        "scores": {
            "apply": 0.0840,
            "requirements": 0.0148,
            "list_courses": 0.0133,
            "fee": 0.0099,
            "duration": 0.0082,
            "scholarship": 0.0063,
            "contact": 0.0053,
            "compare": 0.0048,
        },
    },
)


if __name__ == "__main__":
    print("Historical Cohere scores only; no API request is made.")
    print(json.dumps(SAMPLE_RESULTS, indent=2))
