// ignore: unused_import
import 'package:intl/intl.dart' as intl;
import 'app_localizations.dart';

// ignore_for_file: type=lint

/// The translations for Hindi (`hi`).
class AppL10nHi extends AppL10n {
  AppL10nHi([String locale = 'hi']) : super(locale);

  @override
  String get appName => 'GAIA';

  @override
  String get tagline => 'आपका खेत, अब आपकी समझ में।';

  @override
  String get ok => 'ठीक है';

  @override
  String get cancel => 'रद्द करें';

  @override
  String get retry => 'फिर कोशिश करें';

  @override
  String get close => 'बंद करें';

  @override
  String get save => 'सहेजें';

  @override
  String get copy => 'कॉपी करें';

  @override
  String get copied => 'कॉपी हो गया';

  @override
  String get done => 'हो गया';

  @override
  String get details => 'विवरण';

  @override
  String get loading => 'लोड हो रहा है…';

  @override
  String get errorGeneric => 'कुछ गड़बड़ हो गई। कृपया फिर कोशिश करें।';

  @override
  String get errorNetwork => 'सर्वर तक नहीं पहुँच पा रहे। अपना कनेक्शन जाँचें।';

  @override
  String get errorSessionExpired => 'सत्र समाप्त हो गया। कृपया फिर से साइन इन करें।';

  @override
  String get emptyNothingYet => 'अभी यहाँ कुछ नहीं है';

  @override
  String get logout => 'लॉग आउट';

  @override
  String get confirmLogout => 'GAIA से लॉग आउट करें?';

  @override
  String get signIn => 'साइन इन';

  @override
  String get signUp => 'साइन अप';

  @override
  String get usernameOrPhone => 'यूज़रनेम या फ़ोन';

  @override
  String get password => 'पासवर्ड';

  @override
  String get forgotPassword => 'पासवर्ड भूल गए?';

  @override
  String get fullName => 'पूरा नाम';

  @override
  String get phone => 'फ़ोन नंबर';

  @override
  String get language => 'भाषा';

  @override
  String get chooseLanguage => 'अपनी भाषा चुनें';

  @override
  String get createAccount => 'खाता बनाएँ';

  @override
  String get haveAccount => 'पहले से पंजीकृत हैं? साइन इन करें';

  @override
  String get noAccount => 'नए हैं? साइन अप करें';

  @override
  String get validationRequired => 'आवश्यक';

  @override
  String get validationPhone => 'सही फ़ोन नंबर डालें';

  @override
  String get validationPasswordShort => 'कम से कम 8 अक्षर';

  @override
  String get validationUsernameRule => 'अक्षर से शुरू करें, 3–24 अक्षर, अंक या _';

  @override
  String get usernameTaken => 'यह यूज़रनेम पहले से लिया जा चुका है';

  @override
  String get usernameAvailable => 'यूज़रनेम उपलब्ध है';

  @override
  String get invalidCredentials => 'यूज़रनेम/फ़ोन या पासवर्ड गलत है';

  @override
  String get waitingApprovalTitle => 'मंज़ूरी की प्रतीक्षा';

  @override
  String get waitingApprovalBody => 'आपका अनुरोध भेज दिया गया है। मंज़ूरी मिलने पर आपको एसएमएस से कोड मिलेगा।';

  @override
  String get requestRejected => 'आपका अनुरोध स्वीकार नहीं किया गया।';

  @override
  String get requestExpired => 'कोड की समय सीमा समाप्त हो गई। कृपया फिर से शुरू करें।';

  @override
  String get enterOtpTitle => 'कोड डालें';

  @override
  String get enterOtpBody => 'एसएमएस में आया 6 अंकों का कोड लिखें।';

  @override
  String get otpLabel => 'कोड';

  @override
  String get verify => 'जाँचें';

  @override
  String get otpWrong => 'कोड गलत है। फिर कोशिश करें।';

  @override
  String get setCredentialsTitle => 'बस थोड़ा और';

  @override
  String get username => 'यूज़रनेम';

  @override
  String get newPassword => 'नया पासवर्ड';

  @override
  String get confirmPassword => 'पासवर्ड दोबारा डालें';

  @override
  String get passwordsDontMatch => 'पासवर्ड मेल नहीं खाते';

  @override
  String get resetPassword => 'पासवर्ड रीसेट करें';

  @override
  String get resetBody => 'अपना फ़ोन नंबर डालें। मंज़ूरी के बाद एसएमएस से कोड मिलेगा।';

  @override
  String get sendRequest => 'अनुरोध भेजें';

  @override
  String get serverUrl => 'सर्वर का पता';

  @override
  String get serverUrlHint => 'http://192.168.1.10:8000';

  @override
  String get settings => 'सेटिंग्स';

  @override
  String get tabHome => 'होम';

  @override
  String get tabAsk => 'पूछें';

  @override
  String get tabDiagnose => 'जाँच';

  @override
  String get tabRover => 'रोवर';

  @override
  String get roverOnline => 'रोवर चालू है';

  @override
  String get roverOffline => 'रोवर बंद है';

  @override
  String lastSeen(String time) {
    return 'आख़िरी बार $time';
  }

  @override
  String get sessionRunning => 'सत्र चल रहा है';

  @override
  String get quickAsk => 'GAIA से पूछें';

  @override
  String get quickDiagnose => 'जाँच करें';

  @override
  String get quickNote => 'नोट जोड़ें';

  @override
  String get noteHint => 'अपने खेत के बारे में नोट लिखें';

  @override
  String get noteSaved => 'नोट सहेजा गया';

  @override
  String get today => 'आज';

  @override
  String get noSensorData => 'अभी कोई रीडिंग नहीं';

  @override
  String get noSensorDataHint => 'डेटा जमा करने के लिए रोवर चालू करें।';

  @override
  String get systemStatus => 'सिस्टम की स्थिति';

  @override
  String get sensorTemperature => 'तापमान';

  @override
  String get sensorHumidity => 'आर्द्रता';

  @override
  String get sensorSoilMoisture => 'मिट्टी की नमी';

  @override
  String get sensorSoilMoistureAdc => 'मिट्टी प्रोब (कच्चा मान)';

  @override
  String get sensorMq5 => 'गैस MQ5';

  @override
  String get sensorMq6 => 'गैस MQ6';

  @override
  String get bandCold => 'ठंडा';

  @override
  String get bandCool => 'ठंडक';

  @override
  String get bandComfortable => 'आरामदायक';

  @override
  String get bandHot => 'गर्म';

  @override
  String get bandVeryHot => 'बहुत गर्म';

  @override
  String get bandVeryDryAir => 'बहुत सूखी हवा';

  @override
  String get bandModerate => 'मध्यम';

  @override
  String get bandHumid => 'नम';

  @override
  String get bandVeryHumid => 'बहुत नम';

  @override
  String get bandDry => 'सूखी';

  @override
  String get bandAdequate => 'पर्याप्त';

  @override
  String get bandMoist => 'नम मिट्टी';

  @override
  String get bandSaturated => 'पानी से भरी';

  @override
  String get bandBaseline => 'सामान्य स्तर';

  @override
  String get bandElevated => 'बढ़ा हुआ';

  @override
  String get bandHigh => 'ज़्यादा';

  @override
  String get bandUnknown => '—';

  @override
  String get noteRoverIdle => 'रोवर बंद है। रीडिंग लेने के लिए इसे चालू करें।';

  @override
  String get noteNoDataToday => 'आज अभी तक कोई रीडिंग दर्ज नहीं हुई।';

  @override
  String noteSoilDry(String value) {
    return 'मिट्टी सूखी है ($value%)। जल्द सिंचाई की ज़रूरत हो सकती है।';
  }

  @override
  String noteSoilSaturated(String value) {
    return 'मिट्टी में बहुत पानी है ($value%)। जलभराव पर नज़र रखें।';
  }

  @override
  String noteHumidityHigh(String value) {
    return 'आर्द्रता ज़्यादा है ($value%)। पत्तियों पर फफूंद के लक्षण देखें।';
  }

  @override
  String noteGasElevated(String sensor, String value) {
    return '$sensor गैस सूचकांक बढ़ा हुआ है ($value)।';
  }

  @override
  String noteHeat(String value) {
    return 'गर्मी है ($value°C)। गर्मी का तनाव हो सकता है।';
  }

  @override
  String get noteAllGood => 'आज स्थितियाँ सामान्य दिख रही हैं।';

  @override
  String get noteSessionRunning => 'अभी रोवर का सत्र चल रहा है।';

  @override
  String get coverageRecorded => 'दर्ज हुआ';

  @override
  String get coverageOff => 'बंद था';

  @override
  String get coverageNoReading => 'रीडिंग नहीं';

  @override
  String get coverageOffline => 'ऑफ़लाइन';

  @override
  String get coverageUnknown => 'अज्ञात';

  @override
  String get askHint => 'अपने खेत, फ़सल या योजनाओं के बारे में पूछें';

  @override
  String get askEmptyTitle => 'GAIA से कुछ भी पूछें';

  @override
  String get askEmptyBody => 'आपके सेंसर, फ़सलें, मौसम, पास की दुकानें और सरकारी योजनाएँ।';

  @override
  String get suggestion1 => 'कल मेरी मिट्टी की नमी कैसी थी?';

  @override
  String get suggestion2 => 'इस हफ़्ते गैस की कोई असामान्य रीडिंग?';

  @override
  String get suggestion3 => 'ड्रिप सिंचाई पर कौन सी सब्सिडी मिल सकती है?';

  @override
  String get stageTranslating => 'अनुवाद हो रहा है…';

  @override
  String get stagePlanning => 'सोच रहा है…';

  @override
  String get stageQuerying => 'आपके खेत का डेटा देख रहा है…';

  @override
  String get stageSearching => 'खोज रहा है…';

  @override
  String get stageWriting => 'उत्तर लिख रहा है…';

  @override
  String get chatHistory => 'बातचीत';

  @override
  String get newChat => 'नई बातचीत';

  @override
  String get noChats => 'अभी कोई बातचीत नहीं';

  @override
  String get send => 'भेजें';

  @override
  String get badgeFarmData => 'खेत का डेटा';

  @override
  String get badgeKnowledge => 'खेत के नोट';

  @override
  String get badgeWeb => 'वेब';

  @override
  String get badgePolicy => 'नीति';

  @override
  String get badgeWeather => 'मौसम';

  @override
  String get badgeShops => 'दुकानें';

  @override
  String get badgeGeneral => 'सामान्य';

  @override
  String get badgePartial => 'आंशिक';

  @override
  String get badgeTranslated => 'अनुवादित';

  @override
  String get badgeCloudFallback => 'क्लाउड मॉडल';

  @override
  String get badgeAiVision => 'एआई दृष्टि';

  @override
  String get askUnavailable => 'सहायक अभी उपलब्ध नहीं है।';

  @override
  String get askPartial => 'आँकड़े दिखाए गए हैं, पर स्पष्टीकरण नहीं लिखा जा सका।';

  @override
  String get diagTitle => 'पौधे की जाँच';

  @override
  String get diagTakePhoto => 'कैमरा';

  @override
  String get diagGallery => 'गैलरी';

  @override
  String get diagFromRover => 'रोवर से';

  @override
  String get diagCropHint => 'फ़सल (वैकल्पिक)';

  @override
  String get diagAnalyze => 'जाँच करें';

  @override
  String get diagAnalyzing => 'फ़ोटो की जाँच हो रही है…';

  @override
  String get diagNoImage => 'एक पत्ते की साफ़ फ़ोटो जोड़ें';

  @override
  String get diagResult => 'नतीजा';

  @override
  String get diagFailed => 'जाँच विफल रही। दूसरी फ़ोटो आज़माएँ।';

  @override
  String get diagNotPlant => 'यह पौधे की फ़ोटो नहीं लगती।';

  @override
  String get diagHistory => 'हाल की जाँचें';

  @override
  String get diagEvidence => 'क्या दिखा';

  @override
  String get diagEnvironment => 'खेत की स्थितियाँ';

  @override
  String get diagContextNote => 'स्थितियाँ केवल संदर्भ हैं। ये कारण साबित नहीं करतीं।';

  @override
  String get diagDisclaimer => 'यह एक संभावना है, पक्की बात नहीं। विशेषज्ञ से पुष्टि करें।';

  @override
  String get healthHealthy => 'स्वस्थ';

  @override
  String get healthUnhealthy => 'अस्वस्थ';

  @override
  String get healthUncertain => 'अनिश्चित';

  @override
  String get confidenceRough => 'मोटा भरोसा';

  @override
  String get confidenceCaveat => 'अपरिमाणित संकेतक';

  @override
  String get severityLow => 'कम';

  @override
  String get severityModerate => 'मध्यम';

  @override
  String get severityHigh => 'ज़्यादा';

  @override
  String get severityUnknown => 'अज्ञात';

  @override
  String get roverTitle => 'रोवर';

  @override
  String get roverPreviewWaiting => 'कैमरे का इंतज़ार…';

  @override
  String get switchSoil => 'मिट्टी प्रोब';

  @override
  String get switchSoilHint => 'प्रोब मिट्टी में हो तब चालू रखें';

  @override
  String get switchMq5 => 'गैस सेंसर MQ5';

  @override
  String get switchMq6 => 'गैस सेंसर MQ6';

  @override
  String get switchMqHint => 'बैटरी बचाने के लिए चालू होने पर ही बिजली मिलती है';

  @override
  String warmingUp(int seconds) {
    return 'गर्म हो रहा है · $seconds सेकंड';
  }

  @override
  String get capture => 'फ़ोटो लें';

  @override
  String get captureWaiting => 'फ़ोटो ली जा रही है…';

  @override
  String get captureExpired => 'समय समाप्त हो गया। फिर कोशिश करें।';

  @override
  String get useForDiagnosis => 'जाँच के लिए उपयोग करें';

  @override
  String get roverNoDevice => 'आपके खेत से अभी कोई रोवर जुड़ा नहीं है।';

  @override
  String get profileTitle => 'प्रोफ़ाइल';

  @override
  String get theme => 'थीम';

  @override
  String get themeSystem => 'सिस्टम';

  @override
  String get themeLight => 'हल्की';

  @override
  String get themeDark => 'गहरी';

  @override
  String get farm => 'खेत';

  @override
  String get farmName => 'खेत का नाम';

  @override
  String get farmState => 'राज्य';

  @override
  String get farmDistrict => 'ज़िला';

  @override
  String get saved => 'सहेजा गया';

  @override
  String get admin => 'एडमिन';

  @override
  String get adminLoginTitle => 'एडमिन साइन इन';

  @override
  String get adminUsername => 'एडमिन यूज़रनेम';

  @override
  String get adminPassword => 'एडमिन पासवर्ड';

  @override
  String get adminDashboard => 'एडमिन';

  @override
  String get statActiveUsers => 'सक्रिय उपयोगकर्ता';

  @override
  String get statPending => 'लंबित';

  @override
  String get statRoversOnline => 'चालू रोवर';

  @override
  String get adminRequests => 'अनुरोध';

  @override
  String get adminUsers => 'उपयोगकर्ता';

  @override
  String get adminRovers => 'रोवर';

  @override
  String get sendOtp => 'OTP भेजें';

  @override
  String get resendOtp => 'OTP दोबारा भेजें';

  @override
  String get otpOpenedSms => 'एसएमएस ऐप खुल गया। वहाँ भेजें दबाएँ।';

  @override
  String get reject => 'अस्वीकार करें';

  @override
  String get disable => 'बंद करें';

  @override
  String get purposeSignup => 'साइन-अप';

  @override
  String get purposeReset => 'पासवर्ड रीसेट';

  @override
  String get statusPending => 'लंबित';

  @override
  String get statusSent => 'कोड भेजा गया';

  @override
  String get statusVerified => 'सत्यापित';

  @override
  String get statusRejected => 'अस्वीकृत';

  @override
  String get statusExpired => 'समाप्त';

  @override
  String get registerRover => 'रोवर पंजीकृत करें';

  @override
  String get roverName => 'रोवर का नाम';

  @override
  String get deviceKey => 'डिवाइस की';

  @override
  String get deviceKeyOnce => 'यह सिर्फ़ एक बार दिखेगी। इसे रोवर फ़र्मवेयर में कॉपी करें।';

  @override
  String get adminNoRequests => 'कोई लंबित अनुरोध नहीं';

  @override
  String get adminNoUsers => 'अभी कोई उपयोगकर्ता नहीं';

  @override
  String get adminSmsFailed => 'एसएमएस ऐप नहीं खुल सका।';

  @override
  String get confirmReject => 'यह अनुरोध अस्वीकार करें?';

  @override
  String get confirmDisable => 'इस उपयोगकर्ता को बंद करें?';

  @override
  String get owner => 'मालिक';

  @override
  String get detailsAnswer => 'पूरा उत्तर';

  @override
  String get detailsTools => 'उपयोग किए गए टूल';

  @override
  String get detailsSources => 'स्रोत';

  @override
  String get detailsObservations => 'आँकड़े';

  @override
  String get detailsProvider => 'मॉडल';

  @override
  String get detailsTranslation => 'अनुवाद';

  @override
  String get detailsLatency => 'समय';

  @override
  String get detailsWarnings => 'चेतावनियाँ';

  @override
  String get detailsRaw => 'कच्चा डेटा';

  @override
  String get detailsPlanner => 'योजना';

  @override
  String get driveNeedsNetwork => 'चलाने के लिए फ़ोन का रोवर के नेटवर्क पर होना ज़रूरी है';

  @override
  String get driveStop => 'रुकें';

  @override
  String get driveHint => 'दबाए रखें और खींचकर चलाएँ';

  @override
  String obstacleAhead(int cm) {
    return 'आगे रुकावट · $cm सेमी';
  }

  @override
  String obstacleDanger(int cm) {
    return 'रुकावट बहुत पास · $cm सेमी';
  }

  @override
  String get obstacleUnavailable => 'रुकावट की चेतावनी उपलब्ध नहीं';

  @override
  String get obstacleNoEcho => 'कोई गूँज नहीं (दायरे में कुछ नहीं)';

  @override
  String get roverSettings => 'रोवर सेटिंग्स';

  @override
  String get obstacleStopDistance => 'रुकावट पर रुकने की दूरी';

  @override
  String get obstacleStopHint => 'इससे पास कुछ होने पर रोवर आगे बढ़ना बंद कर देता है।';

  @override
  String get controlKey => 'कंट्रोल की';

  @override
  String get detailsLive => 'लाइव स्थिति';

  @override
  String get liveDistance => 'दूरी';

  @override
  String get liveObstacle => 'रुकावट';

  @override
  String get liveDriving => 'चल रहा है';

  @override
  String get liveAge => 'डेटा की उम्र';

  @override
  String get liveSource => 'स्रोत';

  @override
  String get yes => 'हाँ';

  @override
  String get no => 'नहीं';

  @override
  String get sourceRover => 'रोवर (सीधे)';

  @override
  String get sourceBackend => 'सर्वर';

  @override
  String get driveFailed => 'ड्राइव कमांड नहीं भेजा जा सका';

  @override
  String get voiceListen => 'सुनें';

  @override
  String get voiceStop => 'रोकें';

  @override
  String get voiceNothingToRead => 'पढ़ने के लिए स्क्रीन पर अभी कोई जानकारी नहीं है।';

  @override
  String get voiceUnavailable => 'वॉइस असिस्टेंट अभी उपलब्ध नहीं है।';
}
