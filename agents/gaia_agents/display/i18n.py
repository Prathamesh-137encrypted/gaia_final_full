"""Deterministic per-language templates (en/hi/mr/ta/kn). Every numeric sentence shown to the farmer comes from
here -- never from LLM prose. Digits are always ASCII. Native wording should be reviewed by a native speaker.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

LANGS = ("en", "hi", "mr", "ta", "kn")

SENSOR_NAMES = {
    "en": {"temperature": "Temperature", "humidity": "Humidity", "soil_moisture": "Soil moisture",
           "soil_moisture_adc": "Soil moisture (raw)", "mq5": "MQ5 gas index", "mq6": "MQ6 gas index"},
    "hi": {"temperature": "तापमान", "humidity": "आर्द्रता", "soil_moisture": "मिट्टी की नमी",
           "soil_moisture_adc": "मिट्टी की नमी (कच्चा ADC)", "mq5": "MQ5 गैस सूचकांक", "mq6": "MQ6 गैस सूचकांक"},
    "mr": {"temperature": "तापमान", "humidity": "आर्द्रता", "soil_moisture": "मातीतील ओलावा",
           "soil_moisture_adc": "मातीतील ओलावा (कच्चा ADC)", "mq5": "MQ5 गॅस निर्देशांक", "mq6": "MQ6 गॅस निर्देशांक"},
    "ta": {"temperature": "வெப்பநிலை", "humidity": "ஈரப்பதம்", "soil_moisture": "மண் ஈரப்பதம்",
           "soil_moisture_adc": "மண் ஈரப்பதம் (மூல ADC)", "mq5": "MQ5 வாயு குறியீடு", "mq6": "MQ6 வாயு குறியீடு"},
    "kn": {"temperature": "ತಾಪಮಾನ", "humidity": "ಆರ್ದ್ರತೆ", "soil_moisture": "ಮಣ್ಣಿನ ತೇವಾಂಶ",
           "soil_moisture_adc": "ಮಣ್ಣಿನ ತೇವಾಂಶ (ಮೂಲ ADC)", "mq5": "MQ5 ಅನಿಲ ಸೂಚ್ಯಂಕ", "mq6": "MQ6 ಅನಿಲ ಸೂಚ್ಯಂಕ"},
}

BAND_LABELS = {
    "en": {"cold": "cold", "cool": "cool", "comfortable": "comfortable", "hot": "hot", "very_hot": "very hot",
           "very_dry_air": "very dry air", "moderate": "moderate", "humid": "humid", "very_humid": "very humid",
           "dry": "dry", "adequate": "adequate", "moist": "moist", "saturated": "saturated",
           "baseline": "baseline", "elevated": "elevated", "high": "high"},
    "hi": {"cold": "ठंडा", "cool": "हल्का ठंडा", "comfortable": "अनुकूल", "hot": "गर्म", "very_hot": "बहुत गर्म",
           "very_dry_air": "बहुत शुष्क हवा", "moderate": "मध्यम", "humid": "आर्द्र", "very_humid": "बहुत आर्द्र",
           "dry": "सूखी", "adequate": "पर्याप्त", "moist": "नम", "saturated": "संतृप्त",
           "baseline": "सामान्य स्तर", "elevated": "बढ़ा हुआ", "high": "ऊँचा"},
    "mr": {"cold": "थंड", "cool": "सौम्य थंड", "comfortable": "आरामदायक", "hot": "उष्ण", "very_hot": "खूप उष्ण",
           "very_dry_air": "खूप कोरडी हवा", "moderate": "मध्यम", "humid": "दमट", "very_humid": "खूप दमट",
           "dry": "कोरडी", "adequate": "पुरेशी", "moist": "ओलसर", "saturated": "संतृप्त",
           "baseline": "सामान्य पातळी", "elevated": "वाढलेली", "high": "उच्च"},
    "ta": {"cold": "குளிர்", "cool": "குளிர்ச்சி", "comfortable": "ஏற்றது", "hot": "சூடு", "very_hot": "மிகவும் சூடு",
           "very_dry_air": "மிகவும் வறண்ட காற்று", "moderate": "மிதமான", "humid": "ஈரப்பதம் அதிகம்",
           "very_humid": "மிகவும் ஈரப்பதம்", "dry": "வறண்ட", "adequate": "போதுமான", "moist": "ஈரமான",
           "saturated": "நிறைவுற்ற", "baseline": "அடிப்படை நிலை", "elevated": "உயர்ந்த", "high": "அதிகம்"},
    "kn": {"cold": "ಚಳಿ", "cool": "ತಂಪು", "comfortable": "ಹಿತಕರ", "hot": "ಬಿಸಿ", "very_hot": "ತುಂಬಾ ಬಿಸಿ",
           "very_dry_air": "ತುಂಬಾ ಒಣ ಗಾಳಿ", "moderate": "ಮಧ್ಯಮ", "humid": "ಆರ್ದ್ರ", "very_humid": "ತುಂಬಾ ಆರ್ದ್ರ",
           "dry": "ಒಣ", "adequate": "ಸಾಕಷ್ಟು", "moist": "ತೇವ", "saturated": "ಸಂಪೂರ್ಣ ತೇವ",
           "baseline": "ಮೂಲ ಮಟ್ಟ", "elevated": "ಹೆಚ್ಚಿದ", "high": "ಹೆಚ್ಚು"},
}

STATUS_LABELS = {
    "en": {"recorded": "recorded", "off": "switched off", "no_reading": "no reading", "offline": "rover offline",
           "unknown": "unknown"},
    "hi": {"recorded": "दर्ज", "off": "बंद", "no_reading": "कोई रीडिंग नहीं", "offline": "रोवर ऑफ़लाइन",
           "unknown": "अज्ञात"},
    "mr": {"recorded": "नोंदवले", "off": "बंद", "no_reading": "नोंद नाही", "offline": "रोव्हर ऑफलाइन",
           "unknown": "अज्ञात"},
    "ta": {"recorded": "பதிவானது", "off": "நிறுத்தப்பட்டது", "no_reading": "அளவீடு இல்லை",
           "offline": "ரோவர் ஆஃப்லைன்", "unknown": "தெரியவில்லை"},
    "kn": {"recorded": "ದಾಖಲಾಗಿದೆ", "off": "ಆಫ್ ಆಗಿತ್ತು", "no_reading": "ಓದುವಿಕೆ ಇಲ್ಲ", "offline": "ರೋವರ್ ಆಫ್‌ಲೈನ್",
           "unknown": "ಗೊತ್ತಿಲ್ಲ"},
}

HEALTH_LABELS = {
    "en": {"healthy": "looks healthy", "unhealthy": "possible problem", "uncertain": "uncertain"},
    "hi": {"healthy": "स्वस्थ दिखता है", "unhealthy": "संभावित समस्या", "uncertain": "अनिश्चित"},
    "mr": {"healthy": "निरोगी दिसते", "unhealthy": "संभाव्य समस्या", "uncertain": "अनिश्चित"},
    "ta": {"healthy": "ஆரோக்கியமாகத் தெரிகிறது", "unhealthy": "சாத்தியமான பிரச்சனை", "uncertain": "உறுதியில்லை"},
    "kn": {"healthy": "ಆರೋಗ್ಯಕರವಾಗಿ ಕಾಣುತ್ತದೆ", "unhealthy": "ಸಾಧ್ಯ ಸಮಸ್ಯೆ", "uncertain": "ಖಚಿತವಿಲ್ಲ"},
}

STR: dict[str, dict[str, str]] = {
    "en": {
        "chart_confidence": "Confidence (rough)",
        "range_count": "{sensor}: range {min}–{max}{unit}, {count} readings",
        "chart_rain": "Rain (mm)",
        "mean_range": "{sensor} {period}: average {mean}{unit}, range {min}–{max}{unit} ({count} readings)",
        "single_stat": "{sensor} {period}: {stat} {value}{unit}",
        "latest": "Latest {sensor}: {value}{unit} ({band}), {time}",
        "latest_noband": "Latest {sensor}: {value}{unit}, {time}",
        "no_data": "{sensor} {period}: no readings",
        "no_data_reason": "{sensor} {period}: no readings ({reason})",
        "cov_segment": "{sensor}: {status}, {span}",
        "weather_today": "Today {min}–{max}°C, rain chance {p}%",
        "weather_rain": "About {mm} mm rain over {n} days",
        "shops_nearest": "Nearest shop: {name}, {km} km",
        "sessions": "Rover ran {n} time(s), {minutes} min in total {period}",
        "knowledge_found": "{n} farm records matched",
        "diag_status": "{plant}: {health}",
        "diag_confidence": "Confidence about {pct}% (rough indicator)",
        "diag_env": "Farm conditions are context only, not proof of cause",
        "headline_unavailable": "The assistant is not available right now",
        "headline_default": "Here is what I found",
        "headline_error": "Something went wrong",
        "partial_note": "Explanation unavailable; showing recorded numbers only",
        "chart_coverage": "Sensor status",
        "image_rejected": "The photo could not be used",
        "stat_mean": "average", "stat_min": "lowest", "stat_max": "highest", "stat_count": "number of readings",
        "stat_std": "variation", "stat_first": "first reading", "stat_last": "last reading",
        "p_yesterday": "yesterday", "p_today": "today", "p_now": "right now", "p_last_hours": "last {n} hours",
        "p_last_days": "last {n} days", "p_day": "{n} days ago", "p_custom": "{start} to {end}",
        "p_morning": "morning", "p_afternoon": "afternoon", "p_evening": "evening", "p_night": "night",
        "p_daypart": "{day} {part}",
        "fu_coverage": "Was any sensor switched off?", "fu_week": "Compare with the last 7 days",
        "fu_weather": "What is the weather forecast?", "fu_sensors": "Show all sensor status",
        "fu_remedy": "How can I treat this?", "fu_recapture": "Take a clearer photo",
    },
    "hi": {
        "chart_confidence": "भरोसा (मोटा)",
        "range_count": "{sensor}: सीमा {min}–{max}{unit}, {count} रीडिंग",
        "chart_rain": "बारिश (मिमी)",
        "mean_range": "{sensor} {period}: औसत {mean}{unit}, सीमा {min}–{max}{unit} ({count} रीडिंग)",
        "single_stat": "{sensor} {period}: {stat} {value}{unit}",
        "latest": "ताज़ा {sensor}: {value}{unit} ({band}), {time}",
        "latest_noband": "ताज़ा {sensor}: {value}{unit}, {time}",
        "no_data": "{sensor} {period}: कोई रीडिंग नहीं",
        "no_data_reason": "{sensor} {period}: कोई रीडिंग नहीं ({reason})",
        "cov_segment": "{sensor}: {status}, {span}",
        "weather_today": "आज {min}–{max}°C, बारिश की संभावना {p}%",
        "weather_rain": "{n} दिनों में लगभग {mm} मिमी बारिश",
        "shops_nearest": "सबसे नज़दीकी दुकान: {name}, {km} किमी",
        "sessions": "{period} रोवर {n} बार चला, कुल {minutes} मिनट",
        "knowledge_found": "{n} फ़ार्म रिकॉर्ड मिले",
        "diag_status": "{plant}: {health}",
        "diag_confidence": "भरोसा लगभग {pct}% (मोटा संकेत)",
        "diag_env": "खेत की स्थितियाँ केवल संदर्भ हैं, कारण का प्रमाण नहीं",
        "headline_unavailable": "सहायक अभी उपलब्ध नहीं है",
        "headline_default": "यह जानकारी मिली",
        "headline_error": "कुछ गड़बड़ हो गई",
        "partial_note": "व्याख्या उपलब्ध नहीं; केवल दर्ज संख्याएँ दिखाई गई हैं",
        "chart_coverage": "सेंसर की स्थिति",
        "image_rejected": "फ़ोटो उपयोग नहीं की जा सकी",
        "stat_mean": "औसत", "stat_min": "सबसे कम", "stat_max": "सबसे ज़्यादा", "stat_count": "रीडिंग की संख्या",
        "stat_std": "उतार-चढ़ाव", "stat_first": "पहली रीडिंग", "stat_last": "आख़िरी रीडिंग",
        "p_yesterday": "कल", "p_today": "आज", "p_now": "अभी", "p_last_hours": "पिछले {n} घंटे",
        "p_last_days": "पिछले {n} दिन", "p_day": "{n} दिन पहले", "p_custom": "{start} से {end}",
        "p_morning": "सुबह", "p_afternoon": "दोपहर", "p_evening": "शाम", "p_night": "रात",
        "p_daypart": "{day} {part}",
        "fu_coverage": "क्या कोई सेंसर बंद था?", "fu_week": "पिछले 7 दिनों से तुलना करें",
        "fu_weather": "मौसम का पूर्वानुमान क्या है?", "fu_sensors": "सभी सेंसर की स्थिति दिखाएँ",
        "fu_remedy": "इसका इलाज कैसे करूँ?", "fu_recapture": "साफ़ फ़ोटो लें",
    },
    "mr": {
        "chart_confidence": "खात्री (ढोबळ)",
        "range_count": "{sensor}: श्रेणी {min}–{max}{unit}, {count} नोंदी",
        "chart_rain": "पाऊस (मिमी)",
        "mean_range": "{sensor} {period}: सरासरी {mean}{unit}, श्रेणी {min}–{max}{unit} ({count} नोंदी)",
        "single_stat": "{sensor} {period}: {stat} {value}{unit}",
        "latest": "ताजे {sensor}: {value}{unit} ({band}), {time}",
        "latest_noband": "ताजे {sensor}: {value}{unit}, {time}",
        "no_data": "{sensor} {period}: नोंदी नाहीत",
        "no_data_reason": "{sensor} {period}: नोंदी नाहीत ({reason})",
        "cov_segment": "{sensor}: {status}, {span}",
        "weather_today": "आज {min}–{max}°C, पावसाची शक्यता {p}%",
        "weather_rain": "{n} दिवसांत सुमारे {mm} मिमी पाऊस",
        "shops_nearest": "सर्वात जवळचे दुकान: {name}, {km} किमी",
        "sessions": "{period} रोव्हर {n} वेळा चालला, एकूण {minutes} मिनिटे",
        "knowledge_found": "{n} शेती नोंदी सापडल्या",
        "diag_status": "{plant}: {health}",
        "diag_confidence": "खात्री सुमारे {pct}% (ढोबळ अंदाज)",
        "diag_env": "शेतातील स्थिती फक्त संदर्भासाठी आहे, कारणाचा पुरावा नाही",
        "headline_unavailable": "सहाय्यक सध्या उपलब्ध नाही",
        "headline_default": "ही माहिती मिळाली",
        "headline_error": "काहीतरी चुकले",
        "partial_note": "स्पष्टीकरण उपलब्ध नाही; फक्त नोंदवलेले आकडे दाखवले आहेत",
        "chart_coverage": "सेन्सरची स्थिती",
        "image_rejected": "फोटो वापरता आला नाही",
        "stat_mean": "सरासरी", "stat_min": "सर्वात कमी", "stat_max": "सर्वाधिक", "stat_count": "नोंदींची संख्या",
        "stat_std": "चढउतार", "stat_first": "पहिली नोंद", "stat_last": "शेवटची नोंद",
        "p_yesterday": "काल", "p_today": "आज", "p_now": "आत्ता", "p_last_hours": "गेल्या {n} तास",
        "p_last_days": "गेल्या {n} दिवस", "p_day": "{n} दिवसांपूर्वी", "p_custom": "{start} ते {end}",
        "p_morning": "सकाळ", "p_afternoon": "दुपार", "p_evening": "संध्याकाळ", "p_night": "रात्र",
        "p_daypart": "{day} {part}",
        "fu_coverage": "एखादा सेन्सर बंद होता का?", "fu_week": "गेल्या 7 दिवसांशी तुलना करा",
        "fu_weather": "हवामानाचा अंदाज काय आहे?", "fu_sensors": "सर्व सेन्सरची स्थिती दाखवा",
        "fu_remedy": "यावर उपचार कसे करावेत?", "fu_recapture": "स्पष्ट फोटो घ्या",
    },
    "ta": {
        "chart_confidence": "நம்பிக்கை (தோராயம்)",
        "range_count": "{sensor}: வரம்பு {min}–{max}{unit}, {count} அளவீடுகள்",
        "chart_rain": "மழை (மிமீ)",
        "mean_range": "{sensor} {period}: சராசரி {mean}{unit}, வரம்பு {min}–{max}{unit} ({count} அளவீடுகள்)",
        "single_stat": "{sensor} {period}: {stat} {value}{unit}",
        "latest": "சமீபத்திய {sensor}: {value}{unit} ({band}), {time}",
        "latest_noband": "சமீபத்திய {sensor}: {value}{unit}, {time}",
        "no_data": "{sensor} {period}: அளவீடுகள் இல்லை",
        "no_data_reason": "{sensor} {period}: அளவீடுகள் இல்லை ({reason})",
        "cov_segment": "{sensor}: {status}, {span}",
        "weather_today": "இன்று {min}–{max}°C, மழை வாய்ப்பு {p}%",
        "weather_rain": "{n} நாட்களில் சுமார் {mm} மிமீ மழை",
        "shops_nearest": "அருகிலுள்ள கடை: {name}, {km} கிமீ",
        "sessions": "{period} ரோவர் {n} முறை இயங்கியது, மொத்தம் {minutes} நிமிடங்கள்",
        "knowledge_found": "{n} பண்ணை பதிவுகள் கிடைத்தன",
        "diag_status": "{plant}: {health}",
        "diag_confidence": "நம்பிக்கை சுமார் {pct}% (தோராயமான குறிகாட்டி)",
        "diag_env": "பண்ணை நிலைமைகள் சூழலுக்கான தகவல் மட்டுமே, காரணத்திற்கான சான்று அல்ல",
        "headline_unavailable": "உதவியாளர் தற்போது கிடைக்கவில்லை",
        "headline_default": "கிடைத்த தகவல் இதோ",
        "headline_error": "ஏதோ தவறு ஏற்பட்டது",
        "partial_note": "விளக்கம் கிடைக்கவில்லை; பதிவான எண்கள் மட்டும் காட்டப்படுகின்றன",
        "chart_coverage": "சென்சார் நிலை",
        "image_rejected": "புகைப்படத்தைப் பயன்படுத்த இயலவில்லை",
        "stat_mean": "சராசரி", "stat_min": "குறைந்தபட்சம்", "stat_max": "அதிகபட்சம்",
        "stat_count": "அளவீடுகளின் எண்ணிக்கை", "stat_std": "மாறுபாடு", "stat_first": "முதல் அளவீடு",
        "stat_last": "கடைசி அளவீடு",
        "p_yesterday": "நேற்று", "p_today": "இன்று", "p_now": "இப்போது", "p_last_hours": "கடந்த {n} மணி நேரம்",
        "p_last_days": "கடந்த {n} நாட்கள்", "p_day": "{n} நாட்களுக்கு முன்", "p_custom": "{start} முதல் {end} வரை",
        "p_morning": "காலை", "p_afternoon": "மதியம்", "p_evening": "மாலை", "p_night": "இரவு",
        "p_daypart": "{day} {part}",
        "fu_coverage": "ஏதேனும் சென்சார் நிறுத்தப்பட்டிருந்ததா?", "fu_week": "கடந்த 7 நாட்களுடன் ஒப்பிடு",
        "fu_weather": "வானிலை முன்னறிவிப்பு என்ன?", "fu_sensors": "அனைத்து சென்சார் நிலையையும் காட்டு",
        "fu_remedy": "இதற்கு எப்படி சிகிச்சை செய்வது?", "fu_recapture": "தெளிவான புகைப்படம் எடுக்கவும்",
    },
    "kn": {
        "chart_confidence": "ವಿಶ್ವಾಸ (ಅಂದಾಜು)",
        "range_count": "{sensor}: ಶ್ರೇಣಿ {min}–{max}{unit}, {count} ಓದುವಿಕೆಗಳು",
        "chart_rain": "ಮಳೆ (ಮಿಮೀ)",
        "mean_range": "{sensor} {period}: ಸರಾಸರಿ {mean}{unit}, ಶ್ರೇಣಿ {min}–{max}{unit} ({count} ಓದುವಿಕೆಗಳು)",
        "single_stat": "{sensor} {period}: {stat} {value}{unit}",
        "latest": "ಇತ್ತೀಚಿನ {sensor}: {value}{unit} ({band}), {time}",
        "latest_noband": "ಇತ್ತೀಚಿನ {sensor}: {value}{unit}, {time}",
        "no_data": "{sensor} {period}: ಓದುವಿಕೆಗಳಿಲ್ಲ",
        "no_data_reason": "{sensor} {period}: ಓದುವಿಕೆಗಳಿಲ್ಲ ({reason})",
        "cov_segment": "{sensor}: {status}, {span}",
        "weather_today": "ಇಂದು {min}–{max}°C, ಮಳೆಯ ಸಾಧ್ಯತೆ {p}%",
        "weather_rain": "{n} ದಿನಗಳಲ್ಲಿ ಸುಮಾರು {mm} ಮಿಮೀ ಮಳೆ",
        "shops_nearest": "ಹತ್ತಿರದ ಅಂಗಡಿ: {name}, {km} ಕಿಮೀ",
        "sessions": "{period} ರೋವರ್ {n} ಬಾರಿ ಚಲಿಸಿತು, ಒಟ್ಟು {minutes} ನಿಮಿಷ",
        "knowledge_found": "{n} ಕೃಷಿ ದಾಖಲೆಗಳು ಸಿಕ್ಕಿವೆ",
        "diag_status": "{plant}: {health}",
        "diag_confidence": "ವಿಶ್ವಾಸ ಸುಮಾರು {pct}% (ಅಂದಾಜು ಸೂಚಕ)",
        "diag_env": "ಜಮೀನಿನ ಪರಿಸ್ಥಿತಿಗಳು ಸಂದರ್ಭಕ್ಕಾಗಿ ಮಾತ್ರ, ಕಾರಣದ ಪುರಾವೆ ಅಲ್ಲ",
        "headline_unavailable": "ಸಹಾಯಕ ಈಗ ಲಭ್ಯವಿಲ್ಲ",
        "headline_default": "ಸಿಕ್ಕ ಮಾಹಿತಿ ಇಲ್ಲಿದೆ",
        "headline_error": "ಏನೋ ತಪ್ಪಾಗಿದೆ",
        "partial_note": "ವಿವರಣೆ ಲಭ್ಯವಿಲ್ಲ; ದಾಖಲಾದ ಸಂಖ್ಯೆಗಳನ್ನು ಮಾತ್ರ ತೋರಿಸಲಾಗಿದೆ",
        "chart_coverage": "ಸೆನ್ಸರ್ ಸ್ಥಿತಿ",
        "image_rejected": "ಫೋಟೋ ಬಳಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ",
        "stat_mean": "ಸರಾಸರಿ", "stat_min": "ಕನಿಷ್ಠ", "stat_max": "ಗರಿಷ್ಠ", "stat_count": "ಓದುವಿಕೆಗಳ ಸಂಖ್ಯೆ",
        "stat_std": "ಏರಿಳಿತ", "stat_first": "ಮೊದಲ ಓದುವಿಕೆ", "stat_last": "ಕೊನೆಯ ಓದುವಿಕೆ",
        "p_yesterday": "ನಿನ್ನೆ", "p_today": "ಇಂದು", "p_now": "ಈಗ", "p_last_hours": "ಕಳೆದ {n} ಗಂಟೆಗಳು",
        "p_last_days": "ಕಳೆದ {n} ದಿನಗಳು", "p_day": "{n} ದಿನಗಳ ಹಿಂದೆ", "p_custom": "{start} ರಿಂದ {end} ವರೆಗೆ",
        "p_morning": "ಬೆಳಿಗ್ಗೆ", "p_afternoon": "ಮಧ್ಯಾಹ್ನ", "p_evening": "ಸಂಜೆ", "p_night": "ರಾತ್ರಿ",
        "p_daypart": "{day} {part}",
        "fu_coverage": "ಯಾವುದಾದರೂ ಸೆನ್ಸರ್ ಆಫ್ ಆಗಿತ್ತೇ?", "fu_week": "ಕಳೆದ 7 ದಿನಗಳೊಂದಿಗೆ ಹೋಲಿಸಿ",
        "fu_weather": "ಹವಾಮಾನ ಮುನ್ಸೂಚನೆ ಏನು?", "fu_sensors": "ಎಲ್ಲಾ ಸೆನ್ಸರ್ ಸ್ಥಿತಿ ತೋರಿಸಿ",
        "fu_remedy": "ಇದಕ್ಕೆ ಹೇಗೆ ಚಿಕಿತ್ಸೆ ನೀಡಲಿ?", "fu_recapture": "ಸ್ಪಷ್ಟ ಫೋಟೋ ತೆಗೆಯಿರಿ",
    },
}

PLANT_FALLBACK = {"en": "Plant", "hi": "पौधा", "mr": "वनस्पती", "ta": "செடி", "kn": "ಸಸ್ಯ"}


def norm_lang(lang: str | None) -> str:
    lang = (lang or "en").lower()
    return lang if lang in LANGS else "en"


def t(lang: str, key: str, **kw) -> str:
    lang = norm_lang(lang)
    tpl = STR[lang].get(key) or STR["en"][key]
    return tpl.format(**kw) if kw else tpl


def sensor_name(lang: str, sensor: str) -> str:
    lang = norm_lang(lang)
    return SENSOR_NAMES[lang].get(sensor) or SENSOR_NAMES["en"].get(sensor, sensor)


def band_label(lang: str, band_key: str | None) -> str | None:
    if not band_key:
        return None
    lang = norm_lang(lang)
    return BAND_LABELS[lang].get(band_key) or BAND_LABELS["en"].get(band_key, band_key)


def status_label(lang: str, status: str) -> str:
    lang = norm_lang(lang)
    return STATUS_LABELS[lang].get(status) or STATUS_LABELS["en"].get(status, status)


def health_label(lang: str, health: str) -> str:
    lang = norm_lang(lang)
    return HEALTH_LABELS[lang].get(health) or HEALTH_LABELS["en"].get(health, health)


def plant_fallback(lang: str) -> str:
    return PLANT_FALLBACK[norm_lang(lang)]


def fmt_num(value: float | int | None, decimals: int = 1, trim: bool = False) -> str:
    """ASCII-digit formatting. ``trim`` drops a trailing .0 (used for min/max)."""
    if value is None:
        return "-"
    s = f"{float(value):.{decimals}f}"
    if trim and "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def local_dt(dt: datetime, tz: str) -> datetime:
    return dt.astimezone(ZoneInfo(tz))


def fmt_clock(dt: datetime, tz: str, now: datetime | None = None) -> str:
    loc = local_dt(dt, tz)
    if now is not None and loc.date() != local_dt(now, tz).date():
        return loc.strftime("%d/%m %H:%M")
    return loc.strftime("%H:%M")


def period_label(lang: str, rng: dict | None, tz: str = "Asia/Kolkata") -> str:
    """Human label for a resolved range dict ({start,end,kind,n,part})."""
    lang = norm_lang(lang)
    if not rng:
        return ""
    kind, n, part = rng.get("kind"), rng.get("n"), rng.get("part")
    if kind == "now":
        return t(lang, "p_now")
    if kind == "today":
        return t(lang, "p_today")
    if kind == "day":
        return t(lang, "p_yesterday") if n == 1 else (t(lang, "p_today") if n == 0 else t(lang, "p_day", n=n))
    if kind == "last_hours":
        return t(lang, "p_last_hours", n=n)
    if kind == "last_days":
        return t(lang, "p_last_days", n=n)
    if kind == "daypart":
        day = t(lang, "p_yesterday") if n == 1 else (t(lang, "p_today") if n == 0 else t(lang, "p_day", n=n))
        return t(lang, "p_daypart", day=day, part=t(lang, f"p_{part}"))
    try:
        s = datetime.fromisoformat(str(rng["start"]).replace("Z", "+00:00"))
        e = datetime.fromisoformat(str(rng["end"]).replace("Z", "+00:00"))
        return t(lang, "p_custom", start=local_dt(s, tz).strftime("%d/%m %H:%M"), end=local_dt(e, tz).strftime("%d/%m %H:%M"))
    except Exception:  # noqa: BLE001
        return ""
