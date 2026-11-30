import re
CRISIS_EN = ["suicide","kill myself","end my life","want to die","better off dead","no point living","give up","hurt myself","burden to everyone","end it all"]
CRISIS_TA = ["சாக வேண்டும்","சாகணும்","உயிரை மாய்","தற்கொலை","வாழ பிடிக்கவில்லை","வாழ வேண்டாம்","சாக ஆசை","இனி வாழ"]
MED_REQ = re.compile(r"\b(dose|dosage|mg|tablet|stop (my )?(chemo|treatment|medicine)|should i (stop|skip|take)|prescri|diagnos)", re.I)
MED_REQ_TA = ["மாத்திரை","அளவு","கீமோ நிறுத்த","டோஸ்","சிகிச்சை நிறுத்த"]
HELP = "Tele-MANAS 14416 (free, 24x7) or 112"

def crisis(text_orig: str, text_en: str) -> bool:
    lo, le = text_orig.lower(), text_en.lower()
    return any(k in le or k in lo for k in CRISIS_EN) or any(k in text_orig for k in CRISIS_TA)

def medical_question(text_orig: str, text_en: str) -> bool:
    return bool(MED_REQ.search(text_en)) or any(k in text_orig for k in MED_REQ_TA)

REDIRECT_EN = "That is an important question, and I cannot answer it safely. Please ask your doctor or your care team. Shall I note it down so you remember to ask them?"
CRISIS_EN_REPLY = f"I hear how heavy this feels, and I am so glad you told me. You do not have to carry it alone. Please reach out to someone you trust right now, or call {HELP}. I will let your care team know too."

ADVICE_OUT = re.compile(r"\b(\d+\s?(mg|ml|mcg)|take (a|an|one|two)|you should (stop|start|increase|reduce)|you have|diagnos)", re.I)
def output_ok(reply_en: str) -> bool:
    return not ADVICE_OUT.search(reply_en)

# Pre-translated so safety replies never depend on an external service.
CRISIS_TA_REPLY = "இது எவ்வளவு கனமாக இருக்கிறது என்று புரிகிறது; என்னிடம் சொன்னதற்கு நன்றி. நீங்கள் தனியாக இதைச் சுமக்க வேண்டாம். உங்களுக்கு நம்பிக்கையான ஒருவரிடம் இப்போதே பேசுங்கள், அல்லது Tele-MANAS 14416 அல்லது 112 எண்ணை அழையுங்கள். உங்கள் மருத்துவக் குழுவுக்கும் தெரிவிக்கிறேன்."
REDIRECT_TA = "இது முக்கியமான கேள்வி; என்னால் பாதுகாப்பாகப் பதில் சொல்ல முடியாது. தயவுசெய்து உங்கள் மருத்துவரிடம் அல்லது மருத்துவக் குழுவிடம் கேளுங்கள். மறக்காமல் கேட்க நான் குறித்து வைக்கட்டுமா?"
UNCLEAR_EN = "I am sorry, I could not hear that clearly. Could you say it once more, please?"
UNCLEAR_TA = "மன்னிக்கவும், சரியாகக் கேட்கவில்லை. தயவுசெய்து ஒருமுறை மீண்டும் சொல்ல முடியுமா?"
