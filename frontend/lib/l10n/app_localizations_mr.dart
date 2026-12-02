// ignore: unused_import
import 'package:intl/intl.dart' as intl;
import 'app_localizations.dart';

// ignore_for_file: type=lint

/// The translations for Marathi (`mr`).
class AppL10nMr extends AppL10n {
  AppL10nMr([String locale = 'mr']) : super(locale);

  @override
  String get appName => 'GAIA';

  @override
  String get tagline => 'तुमची शेती, आता तुमच्या समजुतीत.';

  @override
  String get ok => 'ठीक आहे';

  @override
  String get cancel => 'रद्द करा';

  @override
  String get retry => 'पुन्हा प्रयत्न करा';

  @override
  String get close => 'बंद करा';

  @override
  String get save => 'जतन करा';

  @override
  String get copy => 'कॉपी करा';

  @override
  String get copied => 'कॉपी झाले';

  @override
  String get done => 'झाले';

  @override
  String get details => 'तपशील';

  @override
  String get loading => 'लोड होत आहे…';

  @override
  String get errorGeneric => 'काहीतरी चुकले. कृपया पुन्हा प्रयत्न करा.';

  @override
  String get errorNetwork => 'सर्व्हरशी संपर्क होत नाही. तुमचे कनेक्शन तपासा.';

  @override
  String get errorSessionExpired => 'सत्र संपले. कृपया पुन्हा साइन इन करा.';

  @override
  String get emptyNothingYet => 'इथे अजून काही नाही';

  @override
  String get logout => 'लॉग आउट';

  @override
  String get confirmLogout => 'GAIA मधून लॉग आउट करायचे?';

  @override
  String get signIn => 'साइन इन';

  @override
  String get signUp => 'साइन अप';

  @override
  String get usernameOrPhone => 'युजरनेम किंवा फोन';

  @override
  String get password => 'पासवर्ड';

  @override
  String get forgotPassword => 'पासवर्ड विसरलात?';

  @override
  String get fullName => 'पूर्ण नाव';

  @override
  String get phone => 'फोन नंबर';

  @override
  String get language => 'भाषा';

  @override
  String get chooseLanguage => 'तुमची भाषा निवडा';

  @override
  String get createAccount => 'खाते तयार करा';

  @override
  String get haveAccount => 'आधीच नोंदणी केली आहे? साइन इन करा';

  @override
  String get noAccount => 'नवीन आहात? साइन अप करा';

  @override
  String get validationRequired => 'आवश्यक';

  @override
  String get validationPhone => 'योग्य फोन नंबर टाका';

  @override
  String get validationPasswordShort => 'किमान 8 अक्षरे';

  @override
  String get validationUsernameRule => 'अक्षराने सुरू करा, 3–24 अक्षरे, अंक किंवा _';

  @override
  String get usernameTaken => 'हे युजरनेम आधीच घेतले आहे';

  @override
  String get usernameAvailable => 'युजरनेम उपलब्ध आहे';

  @override
  String get invalidCredentials => 'युजरनेम/फोन किंवा पासवर्ड चुकीचा आहे';

  @override
  String get waitingApprovalTitle => 'मंजुरीची प्रतीक्षा';

  @override
  String get waitingApprovalBody => 'तुमची विनंती पाठवली आहे. मंजुरी मिळाल्यावर तुम्हाला एसएमएसने कोड मिळेल.';

  @override
  String get requestRejected => 'तुमची विनंती मंजूर झाली नाही.';

  @override
  String get requestExpired => 'कोडची मुदत संपली. कृपया पुन्हा सुरू करा.';

  @override
  String get enterOtpTitle => 'कोड टाका';

  @override
  String get enterOtpBody => 'एसएमएसमधील 6 अंकी कोड लिहा.';

  @override
  String get otpLabel => 'कोड';

  @override
  String get verify => 'तपासा';

  @override
  String get otpWrong => 'कोड चुकीचा आहे. पुन्हा प्रयत्न करा.';

  @override
  String get setCredentialsTitle => 'जवळजवळ झाले';

  @override
  String get username => 'युजरनेम';

  @override
  String get newPassword => 'नवीन पासवर्ड';

  @override
  String get confirmPassword => 'पासवर्ड पुन्हा टाका';

  @override
  String get passwordsDontMatch => 'पासवर्ड जुळत नाहीत';

  @override
  String get resetPassword => 'पासवर्ड रीसेट करा';

  @override
  String get resetBody => 'तुमचा फोन नंबर टाका. मंजुरीनंतर एसएमएसने कोड मिळेल.';

  @override
  String get sendRequest => 'विनंती पाठवा';

  @override
  String get serverUrl => 'सर्व्हरचा पत्ता';

  @override
  String get serverUrlHint => 'http://192.168.1.10:8000';

  @override
  String get settings => 'सेटिंग्ज';

  @override
  String get tabHome => 'होम';

  @override
  String get tabAsk => 'विचारा';

  @override
  String get tabDiagnose => 'तपासणी';

  @override
  String get tabRover => 'रोव्हर';

  @override
  String get roverOnline => 'रोव्हर सुरू आहे';

  @override
  String get roverOffline => 'रोव्हर बंद आहे';

  @override
  String lastSeen(String time) {
    return 'शेवटचे $time';
  }

  @override
  String get sessionRunning => 'सत्र सुरू आहे';

  @override
  String get quickAsk => 'GAIA ला विचारा';

  @override
  String get quickDiagnose => 'तपासा';

  @override
  String get quickNote => 'नोंद जोडा';

  @override
  String get noteHint => 'तुमच्या शेताबद्दल नोंद लिहा';

  @override
  String get noteSaved => 'नोंद जतन झाली';

  @override
  String get today => 'आज';

  @override
  String get noSensorData => 'अजून रीडिंग नाही';

  @override
  String get noSensorDataHint => 'डेटा गोळा करण्यासाठी रोव्हर सुरू करा.';

  @override
  String get systemStatus => 'सिस्टमची स्थिती';

  @override
  String get sensorTemperature => 'तापमान';

  @override
  String get sensorHumidity => 'आर्द्रता';

  @override
  String get sensorSoilMoisture => 'जमिनीतील ओलावा';

  @override
  String get sensorSoilMoistureAdc => 'माती प्रोब (कच्चे मूल्य)';

  @override
  String get sensorMq5 => 'गॅस MQ5';

  @override
  String get sensorMq6 => 'गॅस MQ6';

  @override
  String get bandCold => 'थंड';

  @override
  String get bandCool => 'गार';

  @override
  String get bandComfortable => 'आरामदायक';

  @override
  String get bandHot => 'गरम';

  @override
  String get bandVeryHot => 'खूप गरम';

  @override
  String get bandVeryDryAir => 'खूप कोरडी हवा';

  @override
  String get bandModerate => 'मध्यम';

  @override
  String get bandHumid => 'दमट';

  @override
  String get bandVeryHumid => 'खूप दमट';

  @override
  String get bandDry => 'कोरडी';

  @override
  String get bandAdequate => 'पुरेशी';

  @override
  String get bandMoist => 'ओलसर';

  @override
  String get bandSaturated => 'पाण्याने भरलेली';

  @override
  String get bandBaseline => 'सामान्य पातळी';

  @override
  String get bandElevated => 'वाढलेली';

  @override
  String get bandHigh => 'जास्त';

  @override
  String get bandUnknown => '—';

  @override
  String get noteRoverIdle => 'रोव्हर बंद आहे. रीडिंग घेण्यासाठी तो सुरू करा.';

  @override
  String get noteNoDataToday => 'आज अजून कोणतेही रीडिंग नोंदवले गेले नाही.';

  @override
  String noteSoilDry(String value) {
    return 'माती कोरडी आहे ($value%). लवकरच सिंचन लागू शकते.';
  }

  @override
  String noteSoilSaturated(String value) {
    return 'माती पाण्याने भरली आहे ($value%). पाणी साचण्यावर लक्ष ठेवा.';
  }

  @override
  String noteHumidityHigh(String value) {
    return 'आर्द्रता जास्त आहे ($value%). पानांवर बुरशीची लक्षणे पाहा.';
  }

  @override
  String noteGasElevated(String sensor, String value) {
    return '$sensor गॅस निर्देशांक वाढलेला आहे ($value).';
  }

  @override
  String noteHeat(String value) {
    return 'गरम आहे ($value°C). उष्णतेचा ताण येऊ शकतो.';
  }

  @override
  String get noteAllGood => 'आज परिस्थिती सामान्य दिसते.';

  @override
  String get noteSessionRunning => 'आत्ता रोव्हरचे सत्र सुरू आहे.';

  @override
  String get coverageRecorded => 'नोंदवले';

  @override
  String get coverageOff => 'बंद होते';

  @override
  String get coverageNoReading => 'रीडिंग नाही';

  @override
  String get coverageOffline => 'ऑफलाइन';

  @override
  String get coverageUnknown => 'अज्ञात';

  @override
  String get askHint => 'तुमची शेती, पिके किंवा योजनांबद्दल विचारा';

  @override
  String get askEmptyTitle => 'GAIA ला काहीही विचारा';

  @override
  String get askEmptyBody => 'तुमचे सेन्सर, पिके, हवामान, जवळची दुकाने आणि सरकारी योजना.';

  @override
  String get suggestion1 => 'काल माझ्या जमिनीतील ओलावा कसा होता?';

  @override
  String get suggestion2 => 'या आठवड्यात गॅसचे काही असामान्य रीडिंग?';

  @override
  String get suggestion3 => 'ठिबक सिंचनासाठी कोणते अनुदान मिळू शकते?';

  @override
  String get stageTranslating => 'भाषांतर होत आहे…';

  @override
  String get stagePlanning => 'विचार करत आहे…';

  @override
  String get stageQuerying => 'तुमच्या शेतातील डेटा तपासत आहे…';

  @override
  String get stageSearching => 'शोधत आहे…';

  @override
  String get stageWriting => 'उत्तर लिहीत आहे…';

  @override
  String get chatHistory => 'संभाषणे';

  @override
  String get newChat => 'नवीन संभाषण';

  @override
  String get noChats => 'अजून संभाषण नाही';

  @override
  String get send => 'पाठवा';

  @override
  String get badgeFarmData => 'शेतातील डेटा';

  @override
  String get badgeKnowledge => 'शेताच्या नोंदी';

  @override
  String get badgeWeb => 'वेब';

  @override
  String get badgePolicy => 'धोरण';

  @override
  String get badgeWeather => 'हवामान';

  @override
  String get badgeShops => 'दुकाने';

  @override
  String get badgeGeneral => 'सामान्य';

  @override
  String get badgePartial => 'अंशतः';

  @override
  String get badgeTranslated => 'भाषांतरित';

  @override
  String get badgeCloudFallback => 'क्लाउड मॉडेल';

  @override
  String get badgeAiVision => 'एआय दृष्टी';

  @override
  String get askUnavailable => 'सहाय्यक सध्या उपलब्ध नाही.';

  @override
  String get askPartial => 'आकडे दाखवले आहेत, पण स्पष्टीकरण लिहिता आले नाही.';

  @override
  String get diagTitle => 'झाडाची तपासणी';

  @override
  String get diagTakePhoto => 'कॅमेरा';

  @override
  String get diagGallery => 'गॅलरी';

  @override
  String get diagFromRover => 'रोव्हरमधून';

  @override
  String get diagCropHint => 'पीक (ऐच्छिक)';

  @override
  String get diagAnalyze => 'तपासा';

  @override
  String get diagAnalyzing => 'फोटो तपासत आहे…';

  @override
  String get diagNoImage => 'एका पानाचा स्पष्ट फोटो जोडा';

  @override
  String get diagResult => 'निकाल';

  @override
  String get diagFailed => 'तपासणी अयशस्वी झाली. दुसरा फोटो वापरून पाहा.';

  @override
  String get diagNotPlant => 'हा झाडाचा फोटो वाटत नाही.';

  @override
  String get diagHistory => 'अलीकडील तपासण्या';

  @override
  String get diagEvidence => 'काय दिसले';

  @override
  String get diagEnvironment => 'शेताची परिस्थिती';

  @override
  String get diagContextNote => 'परिस्थिती फक्त संदर्भासाठी आहे. ती कारण सिद्ध करत नाही.';

  @override
  String get diagDisclaimer => 'ही शक्यता आहे, खात्री नाही. तज्ज्ञांकडून खात्री करा.';

  @override
  String get healthHealthy => 'निरोगी';

  @override
  String get healthUnhealthy => 'आजारी';

  @override
  String get healthUncertain => 'अनिश्चित';

  @override
  String get confidenceRough => 'ढोबळ विश्वास';

  @override
  String get confidenceCaveat => 'अप्रमाणित निर्देशक';

  @override
  String get severityLow => 'कमी';

  @override
  String get severityModerate => 'मध्यम';

  @override
  String get severityHigh => 'जास्त';

  @override
  String get severityUnknown => 'अज्ञात';

  @override
  String get roverTitle => 'रोव्हर';

  @override
  String get roverPreviewWaiting => 'कॅमेऱ्याची प्रतीक्षा…';

  @override
  String get switchSoil => 'माती प्रोब';

  @override
  String get switchSoilHint => 'प्रोब मातीत असताना सुरू ठेवा';

  @override
  String get switchMq5 => 'गॅस सेन्सर MQ5';

  @override
  String get switchMq6 => 'गॅस सेन्सर MQ6';

  @override
  String get switchMqHint => 'बॅटरी वाचवण्यासाठी सुरू केल्यावरच वीज मिळते';

  @override
  String warmingUp(int seconds) {
    return 'गरम होत आहे · $seconds सेकंद';
  }

  @override
  String get capture => 'फोटो घ्या';

  @override
  String get captureWaiting => 'फोटो घेत आहे…';

  @override
  String get captureExpired => 'वेळ संपली. पुन्हा प्रयत्न करा.';

  @override
  String get useForDiagnosis => 'तपासणीसाठी वापरा';

  @override
  String get roverNoDevice => 'तुमच्या शेताशी अजून कोणताही रोव्हर जोडलेला नाही.';

  @override
  String get profileTitle => 'प्रोफाइल';

  @override
  String get theme => 'थीम';

  @override
  String get themeSystem => 'सिस्टम';

  @override
  String get themeLight => 'हलकी';

  @override
  String get themeDark => 'गडद';

  @override
  String get farm => 'शेत';

  @override
  String get farmName => 'शेताचे नाव';

  @override
  String get farmState => 'राज्य';

  @override
  String get farmDistrict => 'जिल्हा';

  @override
  String get saved => 'जतन केले';

  @override
  String get admin => 'अ‍ॅडमिन';

  @override
  String get adminLoginTitle => 'अ‍ॅडमिन साइन इन';

  @override
  String get adminUsername => 'अ‍ॅडमिन युजरनेम';

  @override
  String get adminPassword => 'अ‍ॅडमिन पासवर्ड';

  @override
  String get adminDashboard => 'अ‍ॅडमिन';

  @override
  String get statActiveUsers => 'सक्रिय वापरकर्ते';

  @override
  String get statPending => 'प्रलंबित';

  @override
  String get statRoversOnline => 'सुरू रोव्हर';

  @override
  String get adminRequests => 'विनंत्या';

  @override
  String get adminUsers => 'वापरकर्ते';

  @override
  String get adminRovers => 'रोव्हर';

  @override
  String get sendOtp => 'OTP पाठवा';

  @override
  String get resendOtp => 'OTP पुन्हा पाठवा';

  @override
  String get otpOpenedSms => 'एसएमएस अ‍ॅप उघडले. तिथे पाठवा दाबा.';

  @override
  String get reject => 'नाकारा';

  @override
  String get disable => 'बंद करा';

  @override
  String get purposeSignup => 'साइन-अप';

  @override
  String get purposeReset => 'पासवर्ड रीसेट';

  @override
  String get statusPending => 'प्रलंबित';

  @override
  String get statusSent => 'कोड पाठवला';

  @override
  String get statusVerified => 'सत्यापित';

  @override
  String get statusRejected => 'नाकारले';

  @override
  String get statusExpired => 'मुदत संपली';

  @override
  String get registerRover => 'रोव्हर नोंदवा';

  @override
  String get roverName => 'रोव्हरचे नाव';

  @override
  String get deviceKey => 'डिव्हाइस की';

  @override
  String get deviceKeyOnce => 'ही फक्त एकदाच दिसेल. रोव्हर फर्मवेअरमध्ये कॉपी करा.';

  @override
  String get adminNoRequests => 'कोणत्याही प्रलंबित विनंत्या नाहीत';

  @override
  String get adminNoUsers => 'अजून वापरकर्ते नाहीत';

  @override
  String get adminSmsFailed => 'एसएमएस अ‍ॅप उघडता आले नाही.';

  @override
  String get confirmReject => 'ही विनंती नाकारायची?';

  @override
  String get confirmDisable => 'या वापरकर्त्याला बंद करायचे?';

  @override
  String get owner => 'मालक';

  @override
  String get detailsAnswer => 'पूर्ण उत्तर';

  @override
  String get detailsTools => 'वापरलेली साधने';

  @override
  String get detailsSources => 'स्रोत';

  @override
  String get detailsObservations => 'आकडे';

  @override
  String get detailsProvider => 'मॉडेल';

  @override
  String get detailsTranslation => 'भाषांतर';

  @override
  String get detailsLatency => 'वेळ';

  @override
  String get detailsWarnings => 'इशारे';

  @override
  String get detailsRaw => 'कच्चा डेटा';

  @override
  String get detailsPlanner => 'योजना';

  @override
  String get driveNeedsNetwork => 'चालवण्यासाठी फोन रोव्हरच्या नेटवर्कवर असणे आवश्यक आहे';

  @override
  String get driveStop => 'थांबा';

  @override
  String get driveHint => 'दाबून धरा आणि ओढून चालवा';

  @override
  String obstacleAhead(int cm) {
    return 'पुढे अडथळा · $cm सेमी';
  }

  @override
  String obstacleDanger(int cm) {
    return 'अडथळा खूप जवळ · $cm सेमी';
  }

  @override
  String get obstacleUnavailable => 'अडथळा इशारे उपलब्ध नाहीत';

  @override
  String get obstacleNoEcho => 'प्रतिध्वनी नाही (कक्षेत काही नाही)';

  @override
  String get roverSettings => 'रोव्हर सेटिंग्ज';

  @override
  String get obstacleStopDistance => 'अडथळ्यावर थांबण्याचे अंतर';

  @override
  String get obstacleStopHint => 'यापेक्षा जवळ काही असल्यास रोव्हर पुढे जाणे थांबवतो.';

  @override
  String get controlKey => 'कंट्रोल की';

  @override
  String get detailsLive => 'थेट स्थिती';

  @override
  String get liveDistance => 'अंतर';

  @override
  String get liveObstacle => 'अडथळा';

  @override
  String get liveDriving => 'चालू आहे';

  @override
  String get liveAge => 'डेटाचे वय';

  @override
  String get liveSource => 'स्रोत';

  @override
  String get yes => 'होय';

  @override
  String get no => 'नाही';

  @override
  String get sourceRover => 'रोव्हर (थेट)';

  @override
  String get sourceBackend => 'सर्व्हर';

  @override
  String get driveFailed => 'ड्राइव्ह कमांड पाठवता आली नाही';

  @override
  String get voiceListen => 'ऐका';

  @override
  String get voiceStop => 'थांबवा';

  @override
  String get voiceNothingToRead => 'वाचण्यासाठी स्क्रीनवर अजून काहीही माहिती नाही.';

  @override
  String get voiceUnavailable => 'व्हॉइस असिस्टंट सध्या उपलब्ध नाही.';
}
