"""Short, deterministic call replies in the retailer's preferred language.

Product names and pack sizes come from the catalogue. Quantities and prices come
from validated tool state; this module only supplies the spoken sentence.
"""

from __future__ import annotations
from app.speech_style import format_money

from typing import Any

REPLIES: dict[str, dict[str, str]] = {
    "Telugu": {
        "ask": "ఏ మారికో ఉత్పత్తి, ప్యాక్ సైజ్, ఎన్ని పీసులు కావాలో చెప్పండి.",
        "missed_item": "ముందు చెప్పిన మరో ఉత్పత్తి పేరు స్పష్టంగా వినిపించలేదు; అది ఆర్డర్‌లో చేర్చలేదు. కావాలంటే పేరు, ప్యాక్ సైజ్, సంఖ్య మళ్లీ చెప్పండి.",
        "suggest": "మీ గత ఆర్డర్లలో {items} ఉన్నాయి. ఇప్పుడు ఏ ఉత్పత్తులు, ఎన్ని పీసులు కావాలి?",
        "quantity": "{product} ఎన్ని పీసులు కావాలో చెప్పండి.",
        "choice": "ఈ ప్యాక్‌లలో ఏది కావాలో చెప్పండి: {items}.",
        "added": "{product} {qty} పీసులు ఆర్డర్‌లో చేర్చాను. ఇంకేమైనా కావాలా?",
        "cross_sell": "{product} {qty} పీసులు చేర్చాను. {suggestion} కూడా కావాలా?",
        "offer_followup": "నేను {product} ({price} రూపాయల బిల్లింగ్ ధర) సూచించాను. ఇది కావాలా, లేదా మీ ప్రస్తుత ఆర్డర్ చదివి వినిపించాలా?",
        "readback": "మీ పూర్తి ఆర్డర్: {items}. మొత్తం బిల్లింగ్ విలువ {total} రూపాయలు. ఆర్డర్ కన్ఫర్మ్ చేయమంటారా?",
        "pending": "నేను వింటున్నాను. ఆర్డర్ మీ నిర్ధారణ కోసం ఆగి ఉంది. కన్ఫర్మ్ చేయాలా, మార్చాలా, రద్దు చేయాలా?",
        "confirmed": "మీ ఆర్డర్ {order_id}, మొత్తం {total} రూపాయలు, నిర్ధారించబడింది. ధన్యవాదాలు.",
        "stock": "{product} ప్రస్తుతం స్టాక్‌లో లేదు. {suggestion}",
        "alternative": "బదులుగా {product} కావాలా?",
        "unit": "{product} కోసం బాక్స్‌ల బదులు ఎన్ని విడి {unit} కావాలో చెప్పండి.",
        "wrong_person": "క్షమించండి, తప్పు నంబర్‌కు కాల్ చేశాను. మళ్లీ ఇబ్బంది పెట్టను. ధన్యవాదాలు.",
        "limited": "{product} స్టాక్‌లో {qty} పీసులే ఉన్నాయి. అంతే చేర్చమంటారా?",
        "callback": "సరే, మీరు కోరిన సమయంలో మళ్లీ కాల్ చేస్తాము. ధన్యవాదాలు.",
        "escalated": "మీ సమస్యను మా సేల్స్ టీమ్‌కు పంపాను. వారు మిమ్మల్ని సంప్రదిస్తారు.",
        "closed": "సరే, ఈరోజు ఆర్డర్ నమోదు చేయలేదు. ధన్యవాదాలు.",
        "dnc": "మీ అభ్యర్థన నమోదు చేశాను. ఇకపై మేము కాల్ చేయము. ధన్యవాదాలు.",
        "discount": "అదనపు డిస్కౌంట్‌ను ఇక్కడ ఇవ్వలేను. ధర లేదా స్కీమ్ వివరాలకు సేల్స్ ప్రతినిధిని సంప్రదింపజేస్తాను.",
    },
    "Tamil": {
        "ask": "எந்த மாரிகோ பொருள், பேக் அளவு, எத்தனை பீஸ்கள் வேண்டும் என்று சொல்லுங்கள்.",
        "missed_item": "முன்பு சொன்ன இன்னொரு பொருளின் பெயர் தெளிவாகக் கேட்கவில்லை; அதை ஆர்டரில் சேர்க்கவில்லை. வேண்டுமெனில் பெயர், பேக் அளவு, எண்ணிக்கை மீண்டும் சொல்லுங்கள்.",
        "suggest": "உங்கள் முந்தைய ஆர்டர்களில் {items} உள்ளன. இப்போது எவை, எத்தனை பீஸ்கள் வேண்டும்?",
        "quantity": "{product} எத்தனை பீஸ்கள் வேண்டும்?",
        "choice": "இந்த பேக்குகளில் எது வேண்டும்: {items}?",
        "added": "{product} {qty} பீஸ்கள் ஆர்டரில் சேர்த்தேன். வேறு ஏதாவது வேண்டுமா?",
        "cross_sell": "{product} {qty} பீஸ்கள் சேர்த்தேன். {suggestion} கூட வேண்டுமா?",
        "offer_followup": "{product} ஐ {price} ரூபாய் பில்லிங் விலையில் பரிந்துரைத்தேன். இது வேண்டுமா, அல்லது உங்கள் ஆர்டரை வாசிக்கட்டுமா?",
        "readback": "உங்கள் முழு ஆர்டர்: {items}. மொத்த பில்லிங் தொகை {total} ரூபாய். ஆர்டரை உறுதி செய்யலாமா?",
        "pending": "ஆர்டர் இன்னும் பதிவு செய்யவில்லை. மாற்ற வேண்டுமா அல்லது ரத்து செய்யலாமா?",
        "confirmed": "உங்கள் ஆர்டர் {order_id}, மொத்தம் {total} ரூபாய், உறுதி செய்யப்பட்டது. நன்றி.",
        "stock": "{product} இப்போது இருப்பில் இல்லை. {suggestion}",
        "alternative": "மாற்றாக {product} வேண்டுமா?",
        "unit": "{product} பெட்டிகளுக்கு பதிலாக எத்தனை தனி {unit} வேண்டும் என்று சொல்லுங்கள்.",
        "wrong_person": "மன்னிக்கவும், தவறான எண்ணுக்கு அழைத்துவிட்டேன். நன்றி.",
        "limited": "{product} இருப்பில் {qty} பீஸ்கள் மட்டுமே உள்ளன. அவற்றைச் சேர்க்கலாமா?",
        "callback": "சரி, நீங்கள் சொன்ன நேரத்தில் மீண்டும் அழைக்கிறோம். நன்றி.",
        "escalated": "உங்கள் பிரச்சினையை விற்பனை குழுவிடம் தெரிவித்தேன். அவர்கள் தொடர்புகொள்வார்கள்.",
        "closed": "சரி, இன்று ஆர்டர் பதிவு செய்யவில்லை. நன்றி.",
        "dnc": "உங்கள் கோரிக்கையைப் பதிவு செய்தேன். இனி அழைக்க மாட்டோம். நன்றி.",
        "discount": "கூடுதல் தள்ளுபடியை இங்கே வழங்க முடியாது. திட்ட விவரங்களுக்கு விற்பனை பிரதிநிதி அழைப்பை ஏற்பாடு செய்கிறேன்.",
    },
    "Gujarati": {
        "ask": "કયું મારિકો ઉત્પાદન, પેક સાઇઝ અને કેટલા પીસ જોઈએ છે તે જણાવશો?",
        "missed_item": "પહેલાં કહ્યું તે બીજા ઉત્પાદનનું નામ સ્પષ્ટ સંભળાયું નહીં; તેને ઓર્ડરમાં ઉમેર્યું નથી. જોઈએ તો નામ, પેક સાઇઝ અને સંખ્યા ફરી કહો.",
        "suggest": "તમારા અગાઉના ઓર્ડરમાં {items} હતાં. હવે કયા અને કેટલા પીસ જોઈએ?",
        "quantity": "{product} ના કેટલા પીસ જોઈએ?",
        "choice": "આ પેકમાંથી કયું જોઈએ: {items}?",
        "added": "{product} ના {qty} પીસ ઓર્ડરમાં ઉમેર્યા. બીજું કંઈ જોઈએ?",
        "cross_sell": "{product} ના {qty} પીસ ઉમેર્યા. {suggestion} પણ જોઈએ?",
        "offer_followup": "મેં {product} {price} રૂપિયાના બિલિંગ ભાવે સૂચવ્યું હતું. તે જોઈએ છે કે હાલનો ઓર્ડર વાંચી સંભળાવું?",
        "readback": "તમારો સંપૂર્ણ ઓર્ડર: {items}. કુલ બિલિંગ રકમ {total} રૂપિયા. ઓર્ડર કન્ફર્મ કરું?",
        "pending": "ઓર્ડર હજી મૂક્યો નથી. તેમાં ફેરફાર કરશો કે રદ કરશો?",
        "confirmed": "તમારો ઓર્ડર {order_id}, કુલ {total} રૂપિયા, કન્ફર્મ થયો છે. આભાર.",
        "stock": "{product} અત્યારે સ્ટોકમાં નથી. {suggestion}",
        "alternative": "તેના બદલે {product} જોઈએ?",
        "unit": "{product} માટે બોક્સને બદલે કેટલા અલગ {unit} જોઈએ તે જણાવશો?",
        "wrong_person": "માફ કરશો, ખોટા નંબર પર ફોન કર્યો. આભાર.",
        "limited": "{product} ના માત્ર {qty} પીસ સ્ટોકમાં છે. એટલા ઉમેરું?",
        "callback": "બરાબર, તમે જણાવેલા સમયે ફરી ફોન કરીશું. આભાર.",
        "escalated": "તમારી સમસ્યા વેચાણ ટીમને મોકલી છે. તેઓ સંપર્ક કરશે.",
        "closed": "બરાબર, આજે ઓર્ડર નોંધ્યો નથી. આભાર.",
        "dnc": "તમારી વિનંતી નોંધાઈ છે. હવે અમે ફોન નહીં કરીએ. આભાર.",
        "discount": "અહીં વધારાનું ડિસ્કાઉન્ટ આપી શકાતું નથી. સ્કીમ માટે વેચાણ પ્રતિનિધિનો ફોન ગોઠવી શકું છું.",
    },
    "Marathi": {
        "ask": "कोणते मारिको उत्पादन, पॅक साइज आणि किती नग हवेत ते सांगा.",
        "missed_item": "आधी सांगितलेल्या दुसऱ्या उत्पादनाचे नाव नीट ऐकू आले नाही; ते ऑर्डरमध्ये जोडलेले नाही. हवे असल्यास नाव, पॅक साइज आणि संख्या पुन्हा सांगा.",
        "suggest": "तुमच्या मागील ऑर्डरमध्ये {items} होते. आता कोणते आणि किती नग हवेत?",
        "quantity": "{product} चे किती नग हवेत?",
        "choice": "या पॅकमधून कोणता हवा: {items}?",
        "added": "{product} चे {qty} नग ऑर्डरमध्ये जोडले. आणखी काही हवे आहे का?",
        "cross_sell": "{product} चे {qty} नग जोडले. {suggestion} सुद्धा हवे आहे का?",
        "offer_followup": "मी {product} {price} रुपये बिलिंग दराने सुचवले होते. ते हवे आहे का, की सध्याची ऑर्डर वाचून सांगू?",
        "readback": "तुमची पूर्ण ऑर्डर: {items}. एकूण बिलिंग रक्कम {total} रुपये. ऑर्डर निश्चित करू का?",
        "pending": "ऑर्डर अजून दिलेली नाही. बदल करायचा की रद्द करायची?",
        "confirmed": "तुमची ऑर्डर {order_id}, एकूण {total} रुपये, निश्चित झाली आहे. धन्यवाद.",
        "stock": "{product} सध्या स्टॉकमध्ये नाही. {suggestion}",
        "alternative": "त्याऐवजी {product} हवे आहे का?",
        "unit": "{product} साठी बॉक्सऐवजी किती स्वतंत्र {unit} हवेत ते सांगा.",
        "wrong_person": "माफ करा, चुकीच्या क्रमांकावर फोन केला. धन्यवाद.",
        "limited": "{product} चे फक्त {qty} नग उपलब्ध आहेत. तेवढे जोडू का?",
        "callback": "ठीक आहे, तुम्ही सांगितलेल्या वेळी पुन्हा फोन करू. धन्यवाद.",
        "escalated": "तुमची तक्रार विक्री टीमकडे पाठवली आहे. ते संपर्क करतील.",
        "closed": "ठीक आहे, आज ऑर्डर नोंदवलेली नाही. धन्यवाद.",
        "dnc": "तुमची विनंती नोंदवली आहे. आम्ही पुन्हा फोन करणार नाही. धन्यवाद.",
        "discount": "इथे अतिरिक्त सवलत देऊ शकत नाही. योजनांसाठी विक्री प्रतिनिधीचा फोन लावून देतो.",
    },
    "Kannada": {
        "ask": "ಯಾವ ಮಾರಿಕೋ ಉತ್ಪನ್ನ, ಪ್ಯಾಕ್ ಗಾತ್ರ ಮತ್ತು ಎಷ್ಟು ಪೀಸ್ ಬೇಕು ಎಂದು ಹೇಳಿ.",
        "missed_item": "ಮೊದಲು ಹೇಳಿದ ಇನ್ನೊಂದು ಉತ್ಪನ್ನದ ಹೆಸರು ಸ್ಪಷ್ಟವಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ; ಅದನ್ನು ಆರ್ಡರ್‌ಗೆ ಸೇರಿಸಿಲ್ಲ. ಬೇಕಿದ್ದರೆ ಹೆಸರು, ಪ್ಯಾಕ್ ಗಾತ್ರ ಮತ್ತು ಸಂಖ್ಯೆಯನ್ನು ಮತ್ತೆ ಹೇಳಿ.",
        "suggest": "ನಿಮ್ಮ ಹಿಂದಿನ ಆರ್ಡರ್‌ಗಳಲ್ಲಿ {items} ಇವೆ. ಈಗ ಯಾವುದು, ಎಷ್ಟು ಪೀಸ್ ಬೇಕು?",
        "quantity": "{product} ಎಷ್ಟು ಪೀಸ್ ಬೇಕು?",
        "choice": "ಈ ಪ್ಯಾಕ್‌ಗಳಲ್ಲಿ ಯಾವುದು ಬೇಕು: {items}?",
        "added": "{product} {qty} ಪೀಸ್ ಆರ್ಡರ್‌ಗೆ ಸೇರಿಸಿದ್ದೇನೆ. ಇನ್ನೇನಾದರೂ ಬೇಕೇ?",
        "cross_sell": "{product} {qty} ಪೀಸ್ ಸೇರಿಸಿದ್ದೇನೆ. {suggestion} ಕೂಡ ಬೇಕೇ?",
        "offer_followup": "ನಾನು {product} ಅನ್ನು {price} ರೂಪಾಯಿ ಬಿಲ್ಲಿಂಗ್ ದರಕ್ಕೆ ಸೂಚಿಸಿದ್ದೆ. ಅದು ಬೇಕೇ, ಅಥವಾ ಈಗಿನ ಆರ್ಡರ್ ಓದಿ ಹೇಳಲಾ?",
        "readback": "ನಿಮ್ಮ ಸಂಪೂರ್ಣ ಆರ್ಡರ್: {items}. ಒಟ್ಟು ಬಿಲ್ಲಿಂಗ್ ಮೊತ್ತ {total} ರೂಪಾಯಿ. ಆರ್ಡರ್ ಖಚಿತಪಡಿಸಲೇ?",
        "pending": "ಆರ್ಡರ್ ಇನ್ನೂ ಸಲ್ಲಿಸಿಲ್ಲ. ಬದಲಾಯಿಸಬೇಕೇ ಅಥವಾ ರದ್ದು ಮಾಡಬೇಕೇ?",
        "confirmed": "ನಿಮ್ಮ ಆರ್ಡರ್ {order_id}, ಒಟ್ಟು {total} ರೂಪಾಯಿ, ಖಚಿತವಾಗಿದೆ. ಧನ್ಯವಾದಗಳು.",
        "stock": "{product} ಈಗ ಸ್ಟಾಕ್‌ನಲ್ಲಿ ಇಲ್ಲ. {suggestion}",
        "alternative": "ಬದಲಿಗೆ {product} ಬೇಕೇ?",
        "unit": "{product} ಬಾಕ್ಸ್ ಬದಲು ಎಷ್ಟು ಪ್ರತ್ಯೇಕ {unit} ಬೇಕು ಎಂದು ಹೇಳಿ.",
        "wrong_person": "ಕ್ಷಮಿಸಿ, ತಪ್ಪು ಸಂಖ್ಯೆಗೆ ಕರೆ ಮಾಡಿದ್ದೇನೆ. ಧನ್ಯವಾದಗಳು.",
        "limited": "{product} ಕೇವಲ {qty} ಪೀಸ್ ಲಭ್ಯವಿವೆ. ಅಷ್ಟೇ ಸೇರಿಸಲೇ?",
        "callback": "ಸರಿ, ನೀವು ಹೇಳಿದ ಸಮಯದಲ್ಲಿ ಮತ್ತೆ ಕರೆ ಮಾಡುತ್ತೇವೆ. ಧನ್ಯವಾದಗಳು.",
        "escalated": "ನಿಮ್ಮ ಸಮಸ್ಯೆಯನ್ನು ಮಾರಾಟ ತಂಡಕ್ಕೆ ಕಳುಹಿಸಿದ್ದೇನೆ. ಅವರು ಸಂಪರ್ಕಿಸುತ್ತಾರೆ.",
        "closed": "ಸರಿ, ಇಂದು ಆರ್ಡರ್ ದಾಖಲಿಸಿಲ್ಲ. ಧನ್ಯವಾದಗಳು.",
        "dnc": "ನಿಮ್ಮ ವಿನಂತಿ ದಾಖಲಿಸಲಾಗಿದೆ. ಇನ್ನು ಕರೆ ಮಾಡುವುದಿಲ್ಲ. ಧನ್ಯವಾದಗಳು.",
        "discount": "ಇಲ್ಲಿ ಹೆಚ್ಚುವರಿ ರಿಯಾಯಿತಿ ನೀಡಲು ಸಾಧ್ಯವಿಲ್ಲ. ಯೋಜನೆಗಳಿಗಾಗಿ ಮಾರಾಟ ಪ್ರತಿನಿಧಿಯ ಕರೆ ಏರ್ಪಡಿಸುತ್ತೇನೆ.",
    },
    "Malayalam": {
        "ask": "ഏത് മാരികോ ഉൽപ്പന്നം, പാക്ക് വലുപ്പം, എത്ര എണ്ണം വേണമെന്ന് പറയാമോ?",
        "missed_item": "മുമ്പ് പറഞ്ഞ മറ്റൊരു ഉൽപ്പന്നത്തിന്റെ പേര് വ്യക്തമായി കേട്ടില്ല; അത് ഓർഡറിൽ ചേർത്തിട്ടില്ല. വേണമെങ്കിൽ പേര്, പാക്ക് വലുപ്പം, എണ്ണം വീണ്ടും പറയൂ.",
        "suggest": "നിങ്ങളുടെ പഴയ ഓർഡറിൽ {items} ഉണ്ടായിരുന്നു. ഇപ്പോൾ ഏതൊക്കെയാണ്, എത്ര എണ്ണം വേണം?",
        "quantity": "{product} എത്ര എണ്ണം വേണം?",
        "choice": "ഈ പാക്കുകളിൽ ഏതാണ് വേണ്ടത്: {items}?",
        "added": "{product} {qty} എണ്ണം ഓർഡറിൽ ചേർത്തു. മറ്റെന്തെങ്കിലും വേണോ?",
        "cross_sell": "{product} {qty} എണ്ണം ചേർത്തു. {suggestion} കൂടി വേണോ?",
        "offer_followup": "{product} {price} രൂപ ബില്ലിംഗ് വിലയ്ക്ക് ഞാൻ നിർദേശിച്ചതാണ്. അത് വേണോ, അതോ ഇപ്പോഴത്തെ ഓർഡർ വായിക്കട്ടേ?",
        "readback": "നിങ്ങളുടെ മുഴുവൻ ഓർഡർ: {items}. ആകെ ബില്ലിംഗ് തുക {total} രൂപ. ഓർഡർ സ്ഥിരീകരിക്കട്ടേ?",
        "pending": "ഓർഡർ ഇതുവരെ നൽകിയിട്ടില്ല. മാറ്റണോ റദ്ദാക്കണോ?",
        "confirmed": "നിങ്ങളുടെ ഓർഡർ {order_id}, ആകെ {total} രൂപ, സ്ഥിരീകരിച്ചു. നന്ദി.",
        "stock": "{product} ഇപ്പോൾ സ്റ്റോക്കിലില്ല. {suggestion}",
        "alternative": "പകരം {product} വേണോ?",
        "unit": "{product} ബോക്സിന് പകരം എത്ര പ്രത്യേക {unit} വേണമെന്ന് പറയൂ.",
        "wrong_person": "ക്ഷമിക്കണം, തെറ്റായ നമ്പറിലേക്ക് വിളിച്ചു. നന്ദി.",
        "limited": "{product} {qty} എണ്ണം മാത്രമേ സ്റ്റോക്കുള്ളൂ. അത്രയും ചേർക്കട്ടേ?",
        "callback": "ശരി, നിങ്ങൾ പറഞ്ഞ സമയത്ത് വീണ്ടും വിളിക്കാം. നന്ദി.",
        "escalated": "നിങ്ങളുടെ പ്രശ്നം വിൽപ്പന സംഘത്തെ അറിയിച്ചു. അവർ ബന്ധപ്പെടും.",
        "closed": "ശരി, ഇന്ന് ഓർഡർ രേഖപ്പെടുത്തിയിട്ടില്ല. നന്ദി.",
        "dnc": "നിങ്ങളുടെ അഭ്യർത്ഥന രേഖപ്പെടുത്തി. ഇനി വിളിക്കില്ല. നന്ദി.",
        "discount": "ഇവിടെ അധിക കിഴിവ് നൽകാൻ കഴിയില്ല. പദ്ധതികളുടെ വിവരങ്ങൾക്ക് വിൽപ്പന പ്രതിനിധിയുടെ വിളി ഏർപ്പെടുത്താം.",
    },
    "Bengali": {
        "ask": "কোন মারিকো পণ্য, প্যাকের মাপ এবং কত পিস চান বলবেন?",
        "missed_item": "আগে বলা অন্য পণ্যের নাম স্পষ্ট শুনতে পাইনি; সেটি অর্ডারে যোগ করিনি। চাইলে নাম, প্যাকের মাপ ও সংখ্যা আবার বলুন।",
        "suggest": "আপনার আগের অর্ডারে {items} ছিল। এখন কোনটি এবং কত পিস চান?",
        "quantity": "{product} কত পিস চান?",
        "choice": "এই প্যাকগুলির মধ্যে কোনটি চান: {items}?",
        "added": "{product} {qty} পিস অর্ডারে যোগ করেছি। আর কিছু লাগবে?",
        "cross_sell": "{product} {qty} পিস যোগ করেছি। {suggestion} ও নেবেন?",
        "offer_followup": "আমি {product} {price} টাকা বিলিং দামে প্রস্তাব করেছিলাম। এটি নেবেন, নাকি বর্তমান অর্ডারটি পড়ে শোনাব?",
        "readback": "আপনার সম্পূর্ণ অর্ডার: {items}। মোট বিলিং মূল্য {total} টাকা। অর্ডার নিশ্চিত করব?",
        "pending": "অর্ডার এখনও দেওয়া হয়নি। বদলাবেন না বাতিল করবেন?",
        "confirmed": "আপনার অর্ডার {order_id}, মোট {total} টাকা, নিশ্চিত হয়েছে। ধন্যবাদ।",
        "stock": "{product} এখন স্টকে নেই। {suggestion}",
        "alternative": "বিকল্প হিসেবে {product} নেবেন?",
        "unit": "{product} বাক্সের বদলে কত আলাদা {unit} চান বলুন।",
        "wrong_person": "দুঃখিত, ভুল নম্বরে ফোন করেছি। ধন্যবাদ।",
        "limited": "{product} মাত্র {qty} পিস স্টকে আছে। ওই পরিমাণ দেব?",
        "callback": "ঠিক আছে, আপনার বলা সময়ে আবার ফোন করব। ধন্যবাদ।",
        "escalated": "আপনার সমস্যাটি বিক্রয় দলকে জানিয়েছি। তারা যোগাযোগ করবে।",
        "closed": "ঠিক আছে, আজ কোনো অর্ডার নেওয়া হয়নি। ধন্যবাদ।",
        "dnc": "আপনার অনুরোধ নথিভুক্ত হয়েছে। আমরা আর ফোন করব না। ধন্যবাদ।",
        "discount": "এখানে অতিরিক্ত ছাড় দিতে পারছি না। প্রকল্পের তথ্যের জন্য বিক্রয় প্রতিনিধির ফোনের ব্যবস্থা করব।",
    },
    "Odia": {
        "ask": "କେଉଁ ମାରିକୋ ଉତ୍ପାଦ, ପ୍ୟାକ୍ ଆକାର ଓ କେତେ ପିସ୍ ଦରକାର କହିବେ?",
        "missed_item": "ପୂର୍ବରୁ କହିଥିବା ଅନ୍ୟ ଉତ୍ପାଦର ନାମ ସ୍ପଷ୍ଟ ଶୁଣିପାରିଲି ନାହିଁ; ତାହା ଅର୍ଡରରେ ଯୋଡ଼ାଯାଇନାହିଁ। ଚାହିଁଲେ ନାମ, ପ୍ୟାକ୍ ଆକାର ଓ ସଂଖ୍ୟା ପୁଣି କହନ୍ତୁ।",
        "suggest": "ଆପଣଙ୍କ ପୂର୍ବ ଅର୍ଡରରେ {items} ଥିଲା। ଏବେ କେଉଁଟି ଓ କେତେ ପିସ୍ ଦରକାର?",
        "quantity": "{product} କେତେ ପିସ୍ ଦରକାର?",
        "choice": "ଏହି ପ୍ୟାକ୍‌ଗୁଡ଼ିକ ମଧ୍ୟରୁ କେଉଁଟି ଦରକାର: {items}?",
        "added": "{product} {qty} ପିସ୍ ଅର୍ଡରରେ ଯୋଡ଼ିଛି। ଆଉ କିଛି ଦରକାର?",
        "cross_sell": "{product} {qty} ପିସ୍ ଯୋଡ଼ିଛି। {suggestion} ମଧ୍ୟ ଦରକାର କି?",
        "offer_followup": "ମୁଁ {product} କୁ {price} ଟଙ୍କା ବିଲିଂ ଦରରେ ପ୍ରସ୍ତାବ କରିଥିଲି। ଏହା ନେବେ, ନା ବର୍ତ୍ତମାନର ଅର୍ଡର ପଢ଼ି ଶୁଣାଇବି?",
        "readback": "ଆପଣଙ୍କ ସମ୍ପୂର୍ଣ୍ଣ ଅର୍ଡର: {items}। ମୋଟ ବିଲିଂ ମୂଲ୍ୟ {total} ଟଙ୍କା। ଅର୍ଡର ନିଶ୍ଚିତ କରିବି କି?",
        "pending": "ଅର୍ଡର ଏଯାଏଁ ଦାଖଲ ହୋଇନାହିଁ। ବଦଳାଇବେ କି ବାତିଲ କରିବେ?",
        "confirmed": "ଆପଣଙ୍କ ଅର୍ଡର {order_id}, ମୋଟ {total} ଟଙ୍କା, ନିଶ୍ଚିତ ହୋଇଛି। ଧନ୍ୟବାଦ।",
        "stock": "{product} ବର୍ତ୍ତମାନ ଷ୍ଟକ୍‌ରେ ନାହିଁ। {suggestion}",
        "alternative": "ବଦଳରେ {product} ଦରକାର କି?",
        "unit": "{product} ପାଇଁ ବକ୍ସ ବଦଳରେ କେତେ ଅଲଗା {unit} ଦରକାର କହନ୍ତୁ।",
        "wrong_person": "କ୍ଷମା କରିବେ, ଭୁଲ ନମ୍ବରକୁ କଲ୍ କରିଛି। ଧନ୍ୟବାଦ।",
        "limited": "{product} ମାତ୍ର {qty} ପିସ୍ ଉପଲବ୍ଧ। ସେତିକି ଯୋଡ଼ିବି କି?",
        "callback": "ଠିକ୍ ଅଛି, ଆପଣ କହିଥିବା ସମୟରେ ପୁଣି କଲ୍ କରିବୁ। ଧନ୍ୟବାଦ।",
        "escalated": "ଆପଣଙ୍କ ସମସ୍ୟା ବିକ୍ରୟ ଦଳକୁ ପଠାଇଛି। ସେମାନେ ଯୋଗାଯୋଗ କରିବେ।",
        "closed": "ଠିକ୍ ଅଛି, ଆଜି ଅର୍ଡର ନିଆଯାଇନାହିଁ। ଧନ୍ୟବାଦ।",
        "dnc": "ଆପଣଙ୍କ ଅନୁରୋଧ ନୋଟ୍ କରିଛୁ। ଆଉ କଲ୍ କରିବୁ ନାହିଁ। ଧନ୍ୟବାଦ।",
        "discount": "ଏଠାରେ ଅତିରିକ୍ତ ରିହାତି ଦେଇପାରିବି ନାହିଁ। ଯୋଜନା ପାଇଁ ବିକ୍ରୟ ପ୍ରତିନିଧିଙ୍କ କଲ୍ ବ୍ୟବସ୍ଥା କରିବି।",
    },
    "Punjabi": {
        "ask": "ਕਿਹੜਾ ਮਾਰਿਕੋ ਉਤਪਾਦ, ਪੈਕ ਆਕਾਰ ਅਤੇ ਕਿੰਨੇ ਪੀਸ ਚਾਹੀਦੇ ਹਨ ਦੱਸੋ।",
        "missed_item": "ਪਹਿਲਾਂ ਦੱਸੇ ਦੂਜੇ ਉਤਪਾਦ ਦਾ ਨਾਮ ਸਾਫ਼ ਨਹੀਂ ਸੁਣਿਆ; ਉਹ ਆਰਡਰ ਵਿੱਚ ਨਹੀਂ ਜੋੜਿਆ। ਚਾਹੀਦਾ ਹੋਵੇ ਤਾਂ ਨਾਮ, ਪੈਕ ਆਕਾਰ ਅਤੇ ਗਿਣਤੀ ਫਿਰ ਦੱਸੋ।",
        "suggest": "ਤੁਹਾਡੇ ਪਿਛਲੇ ਆਰਡਰ ਵਿੱਚ {items} ਸਨ। ਹੁਣ ਕਿਹੜੇ ਅਤੇ ਕਿੰਨੇ ਪੀਸ ਚਾਹੀਦੇ ਹਨ?",
        "quantity": "{product} ਦੇ ਕਿੰਨੇ ਪੀਸ ਚਾਹੀਦੇ ਹਨ?",
        "choice": "ਇਨ੍ਹਾਂ ਪੈਕਾਂ ਵਿੱਚੋਂ ਕਿਹੜਾ ਚਾਹੀਦਾ ਹੈ: {items}?",
        "added": "{product} ਦੇ {qty} ਪੀਸ ਆਰਡਰ ਵਿੱਚ ਜੋੜ ਦਿੱਤੇ ਹਨ। ਹੋਰ ਕੁਝ ਚਾਹੀਦਾ ਹੈ?",
        "cross_sell": "{product} ਦੇ {qty} ਪੀਸ ਜੋੜ ਦਿੱਤੇ ਹਨ। {suggestion} ਵੀ ਚਾਹੀਦਾ ਹੈ?",
        "offer_followup": "ਮੈਂ {product} ਨੂੰ {price} ਰੁਪਏ ਬਿਲਿੰਗ ਕੀਮਤ ਤੇ ਸੁਝਾਇਆ ਸੀ। ਇਹ ਚਾਹੀਦਾ ਹੈ ਜਾਂ ਮੌਜੂਦਾ ਆਰਡਰ ਪੜ੍ਹ ਕੇ ਸੁਣਾਵਾਂ?",
        "readback": "ਤੁਹਾਡਾ ਪੂਰਾ ਆਰਡਰ: {items}। ਕੁੱਲ ਬਿਲਿੰਗ ਰਕਮ {total} ਰੁਪਏ। ਆਰਡਰ ਪੱਕਾ ਕਰਾਂ?",
        "pending": "ਆਰਡਰ ਹਾਲੇ ਨਹੀਂ ਲਾਇਆ। ਬਦਲਣਾ ਹੈ ਜਾਂ ਰੱਦ ਕਰਨਾ ਹੈ?",
        "confirmed": "ਤੁਹਾਡਾ ਆਰਡਰ {order_id}, ਕੁੱਲ {total} ਰੁਪਏ, ਪੱਕਾ ਹੋ ਗਿਆ ਹੈ। ਧੰਨਵਾਦ।",
        "stock": "{product} ਇਸ ਵੇਲੇ ਸਟਾਕ ਵਿੱਚ ਨਹੀਂ ਹੈ। {suggestion}",
        "alternative": "ਇਸ ਦੀ ਥਾਂ {product} ਚਾਹੀਦਾ ਹੈ?",
        "unit": "{product} ਲਈ ਡੱਬਿਆਂ ਦੀ ਥਾਂ ਕਿੰਨੇ ਵੱਖਰੇ {unit} ਚਾਹੀਦੇ ਹਨ ਦੱਸੋ।",
        "wrong_person": "ਮਾਫ਼ ਕਰਨਾ, ਗਲਤ ਨੰਬਰ ਤੇ ਫੋਨ ਕੀਤਾ। ਧੰਨਵਾਦ।",
        "limited": "{product} ਦੇ ਸਿਰਫ਼ {qty} ਪੀਸ ਸਟਾਕ ਵਿੱਚ ਹਨ। ਉਨੇ ਜੋੜਾਂ?",
        "callback": "ਠੀਕ ਹੈ, ਤੁਹਾਡੇ ਦੱਸੇ ਸਮੇਂ ਫਿਰ ਫੋਨ ਕਰਾਂਗੇ। ਧੰਨਵਾਦ।",
        "escalated": "ਤੁਹਾਡੀ ਸਮੱਸਿਆ ਵਿਕਰੀ ਟੀਮ ਨੂੰ ਭੇਜ ਦਿੱਤੀ ਹੈ। ਉਹ ਸੰਪਰਕ ਕਰਨਗੇ।",
        "closed": "ਠੀਕ ਹੈ, ਅੱਜ ਕੋਈ ਆਰਡਰ ਦਰਜ ਨਹੀਂ ਕੀਤਾ। ਧੰਨਵਾਦ।",
        "dnc": "ਤੁਹਾਡੀ ਬੇਨਤੀ ਦਰਜ ਹੈ। ਅਸੀਂ ਫਿਰ ਫੋਨ ਨਹੀਂ ਕਰਾਂਗੇ। ਧੰਨਵਾਦ।",
        "discount": "ਇੱਥੇ ਵਾਧੂ ਛੂਟ ਨਹੀਂ ਦੇ ਸਕਦੇ। ਸਕੀਮ ਲਈ ਵਿਕਰੀ ਨੁਮਾਇੰਦੇ ਦਾ ਫੋਨ ਲਗਵਾ ਦੇਵਾਂਗੇ।",
    },
    "Assamese": {
        "ask": "কোনটো মাৰিকো সামগ্ৰী, পেকৰ আকাৰ আৰু কিমানটা লাগে ক’বনে?",
        "missed_item": "আগতে কোৱা আনটো সামগ্ৰীৰ নাম স্পষ্টকৈ শুনা নগ'ল; সেইটো অৰ্ডাৰত যোগ কৰা নাই। লাগিলে নাম, পেকৰ আকাৰ আৰু সংখ্যা আকৌ ক'ব।",
        "suggest": "আপোনাৰ আগৰ অৰ্ডাৰত {items} আছিল। এতিয়া কোনটো আৰু কিমানটা লাগে?",
        "quantity": "{product} কিমানটা লাগে?",
        "choice": "এই পেকবোৰৰ ভিতৰত কোনটো লাগে: {items}?",
        "added": "{product} {qty}টা অৰ্ডাৰত যোগ কৰিলোঁ। আৰু কিবা লাগে নেকি?",
        "cross_sell": "{product} {qty}টা যোগ কৰিলোঁ। {suggestion}ও লাগিব নেকি?",
        "offer_followup": "মই {product} {price} টকা বিলিং দৰত পৰামৰ্শ দিছিলোঁ। এইটো লাগিব নে বৰ্তমানৰ অৰ্ডাৰটো পঢ়ি শুনাম?",
        "readback": "আপোনাৰ সম্পূৰ্ণ অৰ্ডাৰ: {items}। মুঠ বিলিং মূল্য {total} টকা। অৰ্ডাৰ নিশ্চিত কৰোঁনে?",
        "pending": "অৰ্ডাৰ এতিয়াও দিয়া হোৱা নাই। সলনি কৰিব নে বাতিল কৰিব?",
        "confirmed": "আপোনাৰ অৰ্ডাৰ {order_id}, মুঠ {total} টকা, নিশ্চিত হৈছে। ধন্যবাদ।",
        "stock": "{product} এতিয়া ষ্টকত নাই। {suggestion}",
        "alternative": "বিকল্প হিচাপে {product} ল’ব নেকি?",
        "unit": "{product}ৰ বাবে বাকচৰ সলনি কিমান পৃথক {unit} লাগে ক’ব।",
        "wrong_person": "ক্ষমা কৰিব, ভুল নম্বৰত ফোন কৰিছোঁ। ধন্যবাদ।",
        "limited": "{product} মাত্ৰ {qty}টা ষ্টকত আছে। সিমানখিনি যোগ কৰোঁনে?",
        "callback": "ঠিক আছে, আপুনি কোৱা সময়ত পুনৰ ফোন কৰিম। ধন্যবাদ।",
        "escalated": "আপোনাৰ সমস্যাটো বিক্ৰী দলক জনাইছোঁ। তেওঁলোকে যোগাযোগ কৰিব।",
        "closed": "ঠিক আছে, আজি কোনো অৰ্ডাৰ লোৱা হোৱা নাই। ধন্যবাদ।",
        "dnc": "আপোনাৰ অনুৰোধ নথিভুক্ত হৈছে। আমি আৰু ফোন নকৰোঁ। ধন্যবাদ।",
        "discount": "ইয়াত অতিৰিক্ত ৰেহাই দিব নোৱাৰোঁ। আঁচনিৰ বাবে বিক্ৰী প্ৰতিনিধিৰ ফোনৰ ব্যৱস্থা কৰিম।",
    },
}

def _fmt_amount(amount: Any) -> str:
    try:
        rounded = round(float(amount), 2)
        return str(int(round(rounded))) if abs(rounded - round(rounded)) < 0.005 else f"{rounded:.2f}"
    except Exception:
        return str(amount)


def localized_call_reply(session: Any, toolbox: Any, event_start: int, source_text: str) -> str:
    """Render a business-state reply when a regional conversation produced English."""
    if session.state == "ORDER_CONFIRMED":
        order = next((r for r in session.generated_records if r.get("record_type") == "OMS_SALES_ORDER"), None)
        if order:
            return confirmation_closing(session.active_language, order["total_order_value_inr"])
    messages = REPLIES.get(session.active_language)
    if messages is None:
        return source_text

    events = session.tool_events[event_start:]
    latest = events[-1] if events else {}
    tool = latest.get("tool")
    result = latest.get("result") or {}
    cart = session.cart_summary()
    order = next((record for record in session.generated_records
                  if record.get("record_type") == "OMS_SALES_ORDER"), None)

    if session.state == "ORDER_CONFIRMED" and order:
        return messages["confirmed"].format(order_id=order["order_id"], total=_fmt_amount(order["total_order_value_inr"]))
    if session.state == "CALLBACK_SCHEDULED":
        return messages["callback"]
    if session.state == "ESCALATED":
        return messages["escalated"]
    if session.state == "CLOSED_NO_ORDER":
        if any(event.get("tool") == "verify_retailer"
               and event.get("args", {}).get("confirmation_status") == "wrong_person" for event in events):
            return messages["wrong_person"]
        if any(event.get("tool") == "record_preference_or_insight"
               and event.get("args", {}).get("do_not_call") for event in events):
            return messages["dnc"]
        return messages["closed"]
    if tool == "get_cart_readback" and result.get("ok"):
        items = ", ".join(f"{item['product_name']} {item['pack_size']} {item['quantity_units']}"
                          for item in cart["items"])
        warning = messages["missed_item"] + " " if session.unresolved_requests else ""
        return warning + messages["readback"].format(items=items, total=_fmt_amount(cart["total_order_value_inr"]))
    if session.state == "READBACK_PENDING":
        return messages["pending"]

    pending = session.pending_clarification or {}
    if pending.get("type") == "quantity_choice":
        sku = toolbox.store.get_product(pending.get("sku_id", ""))
        if sku:
            or_word = {
                "Hindi": " या ", "Telugu": " లేదా ", "Tamil": " அல்லது ", "Gujarati": " અથવા ",
                "Marathi": " किंवा ", "Kannada": " ಅಥವಾ ", "Malayalam": " അല്ലെങ്കിൽ ",
                "Bengali": " বা ", "Odia": " କିମ୍ବା ", "Assamese": " নে ", "Punjabi": " ਜਾਂ ",
            }.get(session.active_language, " or ")
            options = or_word.join(str(n) for n in pending.get("options", []))
            if session.active_language == "Telugu":
                return f"{sku.product_name} {sku.pack_size} కోసం {options} పీసుల్లో ఏ సంఖ్య సరైనది?"
            return f"{messages['quantity'].format(product=f'{sku.product_name} {sku.pack_size}')} ({options})"
    if pending.get("type") == "unit":
        sku = toolbox.store.get_product(pending.get("sku_id", ""))
        if sku:
            return messages["unit"].format(product=f"{sku.product_name} {sku.pack_size}", unit=sku.selling_unit)
    if pending.get("type") == "sku_choice":
        matches = latest.get("result", {}).get("matches") or []
        items = ", ".join(f"{item['product_name']} {item['pack_size']}" for item in matches[:3])
        if items:
            return messages["choice"].format(items=items)

    cart_event = next((event for event in reversed(events)
                       if event.get("tool") == "upsert_cart_item"), None)
    if cart_event:
        result = cart_event.get("result") or {}
        code = result.get("error_code")
        item = result.get("updated_item") or {}
        product = f"{item.get('product_name', '')} {item.get('pack_size', '')}".strip()
        if code in {"OUT_OF_STOCK", "INSUFFICIENT_STOCK"}:
            sku = toolbox.store.get_product(cart_event.get("args", {}).get("sku_id", ""))
            product = f"{sku.product_name} {sku.pack_size}" if sku else product
            if code == "OUT_OF_STOCK":
                alternatives = result.get("in_stock_alternatives") or []
                suggestion = (
                    messages["alternative"].format(
                        product=f"{alternatives[0]['product_name']} {alternatives[0]['pack_size']}"
                    ) if alternatives else ""
                )
                return messages["stock"].format(product=product, suggestion=suggestion)
            return messages["limited"].format(product=product, qty=result["available_stock_units"])
        if code == "CLARIFY_SELLING_UNIT":
            sku = toolbox.store.get_product(cart_event.get("args", {}).get("sku_id", ""))
            if sku:
                return messages["unit"].format(
                    product=f"{sku.product_name} {sku.pack_size}", unit=sku.selling_unit
                )
        if code:
            return messages["ask"]
        if item:
            if session.cross_sell_offered:
                offer = session.optional_offer if (session.pending_clarification or {}).get("type") == "cross_sell_offer" else None
                if offer and offer["sku_id"] not in session.cart:
                    suggestion = f"{offer['product_name']} {offer['pack_size']}"
                    return messages["cross_sell"].format(
                        product=product, qty=item["quantity_units"], suggestion=suggestion
                    )
            return messages["added"].format(product=product, qty=item["quantity_units"])

    pending = session.pending_clarification or {}
    if pending.get("type") in {"qty_for_sku", "unit"}:
        sku = toolbox.store.get_product(pending.get("sku_id", ""))
        if sku:
            return messages["quantity"].format(product=f"{sku.product_name} {sku.pack_size}")
    if pending.get("type") == "sku_choice":
        matches = latest.get("result", {}).get("matches") or []
        items = ", ".join(f"{item['product_name']} {item['pack_size']}" for item in matches[:3])
        return messages["choice"].format(items=items) if items else messages["ask"]
    if pending.get("type") == "callback_time":
        return messages["callback"]

    if "discount" in source_text.lower() or "discount" in session.transcript[-1]["text"].lower():
        return messages["discount"]

    if session.state == "IDENTITY_VERIFIED":
        recommendations = toolbox.recommender.build_retailer_recommendations(session.retailer_id)
        top = recommendations.get("top_replenishment") or []
        items = ", ".join(f"{item['product_name']} {item['pack_size']}" for item in top[:2])
        if items:
            return messages["suggest"].format(items=items)
    return messages["ask"]


CONFIRMATION_CLOSINGS = {'English': 'Great, your order for {total} rupees is confirmed and recorded for your distributor. Thanks for your time, and have a good day!', 'Hindi': 'बहुत बढ़िया जी, आपका {total} रुपये का ऑर्डर कन्फर्म हो गया है और डिस्ट्रीब्यूटर के लिए दर्ज हो गया है। आपके समय के लिए धन्यवाद, आपका दिन शुभ हो!', 'Telugu': 'సరే అండి, {total} రూపాయల మీ ఆర్డర్ కన్ఫర్మ్ అయ్యింది, డిస్ట్రిబ్యూటర్ కోసం నమోదైంది. మీ సమయానికి ధన్యవాదాలు, మంచి రోజు!', 'Tamil': 'சரி, உங்கள் {total} ரூபாய் ஆர்டர் உறுதியாகி விநியோகஸ்தருக்காகப் பதிவு செய்யப்பட்டுள்ளது. உங்கள் நேரத்திற்கு நன்றி, இனிய நாள்!', 'Kannada': 'ಸರಿ, ನಿಮ್ಮ {total} ರೂಪಾಯಿಯ ಆರ್ಡರ್ ದೃಢಪಟ್ಟಿದೆ ಮತ್ತು ವಿತರಕರಿಗಾಗಿ ದಾಖಲಾಗಿದೆ. ನಿಮ್ಮ ಸಮಯಕ್ಕೆ ಧನ್ಯವಾದಗಳು, ಶುಭ ದಿನ!', 'Malayalam': 'ശരി, നിങ്ങളുടെ {total} രൂപയുടെ ഓർഡർ ഉറപ്പാക്കി വിതരണക്കാരനായി രേഖപ്പെടുത്തിയിട്ടുണ്ട്. സമയം നൽകിയതിന് നന്ദി, നല്ലൊരു ദിവസം ആശംസിക്കുന്നു!', 'Marathi': 'छान, तुमची {total} रुपयांची ऑर्डर कन्फर्म झाली असून वितरकासाठी नोंदवली आहे. वेळ दिल्याबद्दल धन्यवाद, तुमचा दिवस छान जावो!', 'Gujarati': 'સરસ, તમારો {total} રૂપિયાનો ઓર્ડર કન્ફર્મ થઈને ડિસ્ટ્રિબ્યુટર માટે નોંધાઈ ગયો છે. સમય આપવા બદલ આભાર, તમારો દિવસ શુભ રહે!', 'Bengali': 'ঠিক আছে, আপনার {total} টাকার অর্ডার নিশ্চিত হয়ে ডিস্ট্রিবিউটরের জন্য নথিভুক্ত হয়েছে। সময় দেওয়ার জন্য ধন্যবাদ, দিনটা ভালো কাটুক!', 'Odia': 'ଠିକ୍ ଅଛି, ଆପଣଙ୍କ {total} ଟଙ୍କାର ଅର୍ଡର ନିଶ୍ଚିତ ହୋଇ ଡିଷ୍ଟ୍ରିବ୍ୟୁଟରଙ୍କ ପାଇଁ ରେକର୍ଡ ହୋଇଛି। ସମୟ ଦେଇଥିବାରୁ ଧନ୍ୟବାଦ, ଆପଣଙ୍କ ଦିନଟି ଭଲରେ କଟୁ!', 'Assamese': 'ঠিক আছে, আপোনাৰ {total} টকাৰ অৰ্ডাৰ নিশ্চিত হৈ বিতৰকৰ বাবে নথিভুক্ত হৈছে। সময় দিয়াৰ বাবে ধন্যবাদ, আপোনাৰ দিনটো ভাল হওক!', 'Punjabi': 'ਵਧੀਆ ਜੀ, ਤੁਹਾਡਾ {total} ਰੁਪਏ ਦਾ ਆਰਡਰ ਪੱਕਾ ਹੋ ਕੇ ਡਿਸਟ੍ਰੀਬਿਊਟਰ ਲਈ ਦਰਜ ਹੋ ਗਿਆ ਹੈ। ਸਮਾਂ ਦੇਣ ਲਈ ਧੰਨਵਾਦ, ਤੁਹਾਡਾ ਦਿਨ ਚੰਗਾ ਲੰਘੇ!'}

def confirmation_closing(language, total):
    return CONFIRMATION_CLOSINGS.get(language, CONFIRMATION_CLOSINGS["English"]).format(total=format_money(total))
