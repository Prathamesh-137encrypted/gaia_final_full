// ignore: unused_import
import 'package:intl/intl.dart' as intl;
import 'app_localizations.dart';

// ignore_for_file: type=lint

/// The translations for Tamil (`ta`).
class AppL10nTa extends AppL10n {
  AppL10nTa([String locale = 'ta']) : super(locale);

  @override
  String get appName => 'GAIA';

  @override
  String get tagline => 'உங்கள் பண்ணை, உங்களுக்குப் புரியும்படி.';

  @override
  String get ok => 'சரி';

  @override
  String get cancel => 'ரத்து செய்';

  @override
  String get retry => 'மீண்டும் முயற்சி';

  @override
  String get close => 'மூடு';

  @override
  String get save => 'சேமி';

  @override
  String get copy => 'நகலெடு';

  @override
  String get copied => 'நகலெடுக்கப்பட்டது';

  @override
  String get done => 'முடிந்தது';

  @override
  String get details => 'விவரங்கள்';

  @override
  String get loading => 'ஏற்றுகிறது…';

  @override
  String get errorGeneric => 'ஏதோ தவறு நடந்தது. மீண்டும் முயற்சிக்கவும்.';

  @override
  String get errorNetwork => 'சர்வரை அடைய முடியவில்லை. இணைப்பைச் சரிபார்க்கவும்.';

  @override
  String get errorSessionExpired => 'அமர்வு முடிந்தது. மீண்டும் உள்நுழையவும்.';

  @override
  String get emptyNothingYet => 'இங்கே இன்னும் எதுவும் இல்லை';

  @override
  String get logout => 'வெளியேறு';

  @override
  String get confirmLogout => 'GAIA-வில் இருந்து வெளியேறவா?';

  @override
  String get signIn => 'உள்நுழை';

  @override
  String get signUp => 'பதிவு செய்';

  @override
  String get usernameOrPhone => 'பயனர்பெயர் அல்லது தொலைபேசி';

  @override
  String get password => 'கடவுச்சொல்';

  @override
  String get forgotPassword => 'கடவுச்சொல் மறந்துவிட்டதா?';

  @override
  String get fullName => 'முழுப் பெயர்';

  @override
  String get phone => 'தொலைபேசி எண்';

  @override
  String get language => 'மொழி';

  @override
  String get chooseLanguage => 'உங்கள் மொழியைத் தேர்ந்தெடுக்கவும்';

  @override
  String get createAccount => 'கணக்கை உருவாக்கு';

  @override
  String get haveAccount => 'ஏற்கனவே பதிவு செய்தீர்களா? உள்நுழை';

  @override
  String get noAccount => 'புதியவரா? பதிவு செய்';

  @override
  String get validationRequired => 'தேவை';

  @override
  String get validationPhone => 'சரியான தொலைபேசி எண்ணை உள்ளிடவும்';

  @override
  String get validationPasswordShort => 'குறைந்தது 8 எழுத்துகள்';

  @override
  String get validationUsernameRule => 'எழுத்தில் தொடங்கவும், 3–24 எழுத்துகள், எண்கள் அல்லது _';

  @override
  String get usernameTaken => 'இந்தப் பயனர்பெயர் ஏற்கனவே எடுக்கப்பட்டது';

  @override
  String get usernameAvailable => 'பயனர்பெயர் கிடைக்கிறது';

  @override
  String get invalidCredentials => 'பயனர்பெயர்/தொலைபேசி அல்லது கடவுச்சொல் தவறு';

  @override
  String get waitingApprovalTitle => 'ஒப்புதலுக்காகக் காத்திருக்கிறது';

  @override
  String get waitingApprovalBody => 'உங்கள் கோரிக்கை அனுப்பப்பட்டது. ஒப்புதல் கிடைத்ததும் SMS மூலம் குறியீடு வரும்.';

  @override
  String get requestRejected => 'உங்கள் கோரிக்கை ஏற்கப்படவில்லை.';

  @override
  String get requestExpired => 'குறியீடு காலாவதியானது. மீண்டும் தொடங்கவும்.';

  @override
  String get enterOtpTitle => 'குறியீட்டை உள்ளிடவும்';

  @override
  String get enterOtpBody => 'SMS-இல் வந்த 6 இலக்கக் குறியீட்டை உள்ளிடவும்.';

  @override
  String get otpLabel => 'குறியீடு';

  @override
  String get verify => 'சரிபார்';

  @override
  String get otpWrong => 'குறியீடு தவறு. மீண்டும் முயற்சிக்கவும்.';

  @override
  String get setCredentialsTitle => 'கிட்டத்தட்ட முடிந்தது';

  @override
  String get username => 'பயனர்பெயர்';

  @override
  String get newPassword => 'புதிய கடவுச்சொல்';

  @override
  String get confirmPassword => 'கடவுச்சொல்லை உறுதிசெய்';

  @override
  String get passwordsDontMatch => 'கடவுச்சொற்கள் பொருந்தவில்லை';

  @override
  String get resetPassword => 'கடவுச்சொல்லை மீட்டமை';

  @override
  String get resetBody => 'உங்கள் தொலைபேசி எண்ணை உள்ளிடவும். ஒப்புதலுக்குப் பிறகு SMS மூலம் குறியீடு வரும்.';

  @override
  String get sendRequest => 'கோரிக்கை அனுப்பு';

  @override
  String get serverUrl => 'சர்வர் முகவரி';

  @override
  String get serverUrlHint => 'http://192.168.1.10:8000';

  @override
  String get settings => 'அமைப்புகள்';

  @override
  String get tabHome => 'முகப்பு';

  @override
  String get tabAsk => 'கேள்';

  @override
  String get tabDiagnose => 'கண்டறி';

  @override
  String get tabRover => 'ரோவர்';

  @override
  String get roverOnline => 'ரோவர் இயங்குகிறது';

  @override
  String get roverOffline => 'ரோவர் இணைப்பில் இல்லை';

  @override
  String lastSeen(String time) {
    return 'கடைசியாக $time';
  }

  @override
  String get sessionRunning => 'அமர்வு நடக்கிறது';

  @override
  String get quickAsk => 'GAIA-விடம் கேள்';

  @override
  String get quickDiagnose => 'கண்டறி';

  @override
  String get quickNote => 'குறிப்பு சேர்';

  @override
  String get noteHint => 'உங்கள் பண்ணையைப் பற்றி குறிப்பு எழுதுங்கள்';

  @override
  String get noteSaved => 'குறிப்பு சேமிக்கப்பட்டது';

  @override
  String get today => 'இன்று';

  @override
  String get noSensorData => 'இன்னும் அளவீடுகள் இல்லை';

  @override
  String get noSensorDataHint => 'தரவு சேகரிக்க ரோவரை இயக்கவும்.';

  @override
  String get systemStatus => 'அமைப்பு நிலை';

  @override
  String get sensorTemperature => 'வெப்பநிலை';

  @override
  String get sensorHumidity => 'ஈரப்பதம்';

  @override
  String get sensorSoilMoisture => 'மண் ஈரம்';

  @override
  String get sensorSoilMoistureAdc => 'மண் ஆய்வி (மூல மதிப்பு)';

  @override
  String get sensorMq5 => 'வாயு MQ5';

  @override
  String get sensorMq6 => 'வாயு MQ6';

  @override
  String get bandCold => 'குளிர்';

  @override
  String get bandCool => 'குளுமை';

  @override
  String get bandComfortable => 'வசதியானது';

  @override
  String get bandHot => 'வெப்பம்';

  @override
  String get bandVeryHot => 'மிக வெப்பம்';

  @override
  String get bandVeryDryAir => 'மிக வறண்ட காற்று';

  @override
  String get bandModerate => 'மிதமானது';

  @override
  String get bandHumid => 'ஈரமான காற்று';

  @override
  String get bandVeryHumid => 'மிக ஈரமான காற்று';

  @override
  String get bandDry => 'வறண்டது';

  @override
  String get bandAdequate => 'போதுமானது';

  @override
  String get bandMoist => 'ஈரமானது';

  @override
  String get bandSaturated => 'நீர் நிரம்பியது';

  @override
  String get bandBaseline => 'இயல்பு நிலை';

  @override
  String get bandElevated => 'அதிகரித்தது';

  @override
  String get bandHigh => 'அதிகம்';

  @override
  String get bandUnknown => '—';

  @override
  String get noteRoverIdle => 'ரோவர் செயலற்று உள்ளது. அளவீடுகளுக்கு அதை இயக்கவும்.';

  @override
  String get noteNoDataToday => 'இன்று இன்னும் அளவீடுகள் பதிவாகவில்லை.';

  @override
  String noteSoilDry(String value) {
    return 'மண் வறண்டுள்ளது ($value%). விரைவில் பாசனம் தேவைப்படலாம்.';
  }

  @override
  String noteSoilSaturated(String value) {
    return 'மண்ணில் நீர் நிரம்பியுள்ளது ($value%). நீர் தேங்குவதைக் கவனியுங்கள்.';
  }

  @override
  String noteHumidityHigh(String value) {
    return 'ஈரப்பதம் அதிகம் ($value%). இலைகளில் பூஞ்சை அறிகுறிகளைக் கவனியுங்கள்.';
  }

  @override
  String noteGasElevated(String sensor, String value) {
    return '$sensor வாயு குறியீடு அதிகரித்துள்ளது ($value).';
  }

  @override
  String noteHeat(String value) {
    return 'வெப்பமாக உள்ளது ($value°C). வெப்ப அழுத்தம் ஏற்படலாம்.';
  }

  @override
  String get noteAllGood => 'இன்று நிலைமைகள் இயல்பாகத் தெரிகின்றன.';

  @override
  String get noteSessionRunning => 'இப்போது ரோவர் அமர்வு நடக்கிறது.';

  @override
  String get coverageRecorded => 'பதிவானது';

  @override
  String get coverageOff => 'அணைக்கப்பட்டது';

  @override
  String get coverageNoReading => 'அளவீடு இல்லை';

  @override
  String get coverageOffline => 'இணைப்பில் இல்லை';

  @override
  String get coverageUnknown => 'தெரியவில்லை';

  @override
  String get askHint => 'உங்கள் பண்ணை, பயிர்கள் அல்லது திட்டங்களைப் பற்றி கேளுங்கள்';

  @override
  String get askEmptyTitle => 'GAIA-விடம் எதையும் கேளுங்கள்';

  @override
  String get askEmptyBody => 'உங்கள் சென்சார்கள், பயிர்கள், வானிலை, அருகிலுள்ள கடைகள், அரசுத் திட்டங்கள்.';

  @override
  String get suggestion1 => 'நேற்று என் மண் ஈரம் எப்படி இருந்தது?';

  @override
  String get suggestion2 => 'இந்த வாரம் வாயு அளவீடுகளில் ஏதேனும் அசாதாரணம்?';

  @override
  String get suggestion3 => 'சொட்டுநீர்ப் பாசனத்துக்கு என்ன மானியம் கிடைக்கும்?';

  @override
  String get stageTranslating => 'மொழிபெயர்க்கிறது…';

  @override
  String get stagePlanning => 'யோசிக்கிறது…';

  @override
  String get stageQuerying => 'உங்கள் பண்ணைத் தரவைப் பார்க்கிறது…';

  @override
  String get stageSearching => 'தேடுகிறது…';

  @override
  String get stageWriting => 'பதிலை எழுதுகிறது…';

  @override
  String get chatHistory => 'உரையாடல்கள்';

  @override
  String get newChat => 'புதிய உரையாடல்';

  @override
  String get noChats => 'இன்னும் உரையாடல்கள் இல்லை';

  @override
  String get send => 'அனுப்பு';

  @override
  String get badgeFarmData => 'பண்ணைத் தரவு';

  @override
  String get badgeKnowledge => 'பண்ணைக் குறிப்புகள்';

  @override
  String get badgeWeb => 'இணையம்';

  @override
  String get badgePolicy => 'கொள்கை';

  @override
  String get badgeWeather => 'வானிலை';

  @override
  String get badgeShops => 'கடைகள்';

  @override
  String get badgeGeneral => 'பொது';

  @override
  String get badgePartial => 'பகுதி';

  @override
  String get badgeTranslated => 'மொழிபெயர்க்கப்பட்டது';

  @override
  String get badgeCloudFallback => 'கிளவுட் மாடல்';

  @override
  String get badgeAiVision => 'AI பார்வை';

  @override
  String get askUnavailable => 'உதவியாளர் இப்போது கிடைக்கவில்லை.';

  @override
  String get askPartial => 'எண்கள் காட்டப்பட்டுள்ளன, ஆனால் விளக்கம் எழுத முடியவில்லை.';

  @override
  String get diagTitle => 'தாவரத்தைக் கண்டறி';

  @override
  String get diagTakePhoto => 'கேமரா';

  @override
  String get diagGallery => 'கேலரி';

  @override
  String get diagFromRover => 'ரோவரிலிருந்து';

  @override
  String get diagCropHint => 'பயிர் (விருப்பம்)';

  @override
  String get diagAnalyze => 'ஆய்வு செய்';

  @override
  String get diagAnalyzing => 'புகைப்படத்தை ஆய்வு செய்கிறது…';

  @override
  String get diagNoImage => 'ஒரு இலையின் தெளிவான புகைப்படத்தைச் சேர்க்கவும்';

  @override
  String get diagResult => 'முடிவு';

  @override
  String get diagFailed => 'கண்டறிதல் தோல்வியடைந்தது. வேறு புகைப்படத்தை முயற்சிக்கவும்.';

  @override
  String get diagNotPlant => 'இது தாவரப் புகைப்படம் போலத் தெரியவில்லை.';

  @override
  String get diagHistory => 'சமீபத்திய கண்டறிதல்கள்';

  @override
  String get diagEvidence => 'என்ன தெரிந்தது';

  @override
  String get diagEnvironment => 'பண்ணை நிலைமைகள்';

  @override
  String get diagContextNote => 'நிலைமைகள் பின்னணித் தகவல் மட்டுமே. அவை காரணத்தை நிரூபிக்காது.';

  @override
  String get diagDisclaimer => 'இது ஒரு சாத்தியம், உறுதி அல்ல. நிபுணரிடம் உறுதிசெய்யுங்கள்.';

  @override
  String get healthHealthy => 'ஆரோக்கியம்';

  @override
  String get healthUnhealthy => 'ஆரோக்கியமற்றது';

  @override
  String get healthUncertain => 'உறுதியில்லை';

  @override
  String get confidenceRough => 'தோராய நம்பிக்கை';

  @override
  String get confidenceCaveat => 'அளவீடு செய்யப்படாத குறிகாட்டி';

  @override
  String get severityLow => 'குறைவு';

  @override
  String get severityModerate => 'மிதமானது';

  @override
  String get severityHigh => 'அதிகம்';

  @override
  String get severityUnknown => 'தெரியவில்லை';

  @override
  String get roverTitle => 'ரோவர்';

  @override
  String get roverPreviewWaiting => 'கேமராவுக்காகக் காத்திருக்கிறது…';

  @override
  String get switchSoil => 'மண் ஆய்வி';

  @override
  String get switchSoilHint => 'ஆய்வி மண்ணில் இருக்கும்போது இயக்கவும்';

  @override
  String get switchMq5 => 'வாயு சென்சார் MQ5';

  @override
  String get switchMq6 => 'வாயு சென்சார் MQ6';

  @override
  String get switchMqHint => 'பேட்டரியைச் சேமிக்க, இயக்கும்போது மட்டுமே மின்சாரம்';

  @override
  String warmingUp(int seconds) {
    return 'சூடாகிறது · $seconds வி';
  }

  @override
  String get capture => 'புகைப்படம் எடு';

  @override
  String get captureWaiting => 'புகைப்படம் எடுக்கிறது…';

  @override
  String get captureExpired => 'நேரம் முடிந்தது. மீண்டும் முயற்சிக்கவும்.';

  @override
  String get useForDiagnosis => 'கண்டறிய பயன்படுத்து';

  @override
  String get roverNoDevice => 'உங்கள் பண்ணையுடன் இன்னும் ரோவர் இணைக்கப்படவில்லை.';

  @override
  String get profileTitle => 'சுயவிவரம்';

  @override
  String get theme => 'தீம்';

  @override
  String get themeSystem => 'கணினி';

  @override
  String get themeLight => 'வெளிர்';

  @override
  String get themeDark => 'இருண்ட';

  @override
  String get farm => 'பண்ணை';

  @override
  String get farmName => 'பண்ணையின் பெயர்';

  @override
  String get farmState => 'மாநிலம்';

  @override
  String get farmDistrict => 'மாவட்டம்';

  @override
  String get saved => 'சேமிக்கப்பட்டது';

  @override
  String get admin => 'நிர்வாகி';

  @override
  String get adminLoginTitle => 'நிர்வாகி உள்நுழைவு';

  @override
  String get adminUsername => 'நிர்வாகி பயனர்பெயர்';

  @override
  String get adminPassword => 'நிர்வாகி கடவுச்சொல்';

  @override
  String get adminDashboard => 'நிர்வாகி';

  @override
  String get statActiveUsers => 'செயலில் உள்ள பயனர்கள்';

  @override
  String get statPending => 'நிலுவையில்';

  @override
  String get statRoversOnline => 'இயங்கும் ரோவர்கள்';

  @override
  String get adminRequests => 'கோரிக்கைகள்';

  @override
  String get adminUsers => 'பயனர்கள்';

  @override
  String get adminRovers => 'ரோவர்கள்';

  @override
  String get sendOtp => 'OTP அனுப்பு';

  @override
  String get resendOtp => 'OTP மீண்டும் அனுப்பு';

  @override
  String get otpOpenedSms => 'SMS செயலி திறந்தது. அங்கு அனுப்பு என்பதைத் தட்டவும்.';

  @override
  String get reject => 'நிராகரி';

  @override
  String get disable => 'முடக்கு';

  @override
  String get purposeSignup => 'பதிவு';

  @override
  String get purposeReset => 'கடவுச்சொல் மீட்டமைப்பு';

  @override
  String get statusPending => 'நிலுவையில்';

  @override
  String get statusSent => 'குறியீடு அனுப்பப்பட்டது';

  @override
  String get statusVerified => 'சரிபார்க்கப்பட்டது';

  @override
  String get statusRejected => 'நிராகரிக்கப்பட்டது';

  @override
  String get statusExpired => 'காலாவதியானது';

  @override
  String get registerRover => 'ரோவரைப் பதிவு செய்';

  @override
  String get roverName => 'ரோவர் பெயர்';

  @override
  String get deviceKey => 'சாதன விசை';

  @override
  String get deviceKeyOnce => 'ஒருமுறை மட்டுமே காட்டப்படும். ரோவர் ஃபர்ம்வேரில் நகலெடுக்கவும்.';

  @override
  String get adminNoRequests => 'நிலுவையில் கோரிக்கைகள் இல்லை';

  @override
  String get adminNoUsers => 'இன்னும் பயனர்கள் இல்லை';

  @override
  String get adminSmsFailed => 'SMS செயலியைத் திறக்க முடியவில்லை.';

  @override
  String get confirmReject => 'இந்தக் கோரிக்கையை நிராகரிக்கவா?';

  @override
  String get confirmDisable => 'இந்தப் பயனரை முடக்கவா?';

  @override
  String get owner => 'உரிமையாளர்';

  @override
  String get detailsAnswer => 'முழு பதில்';

  @override
  String get detailsTools => 'பயன்படுத்திய கருவிகள்';

  @override
  String get detailsSources => 'ஆதாரங்கள்';

  @override
  String get detailsObservations => 'எண்கள்';

  @override
  String get detailsProvider => 'மாடல்';

  @override
  String get detailsTranslation => 'மொழிபெயர்ப்பு';

  @override
  String get detailsLatency => 'நேரம்';

  @override
  String get detailsWarnings => 'எச்சரிக்கைகள்';

  @override
  String get detailsRaw => 'மூலத் தரவு';

  @override
  String get detailsPlanner => 'திட்டம்';

  @override
  String get driveNeedsNetwork => 'ஓட்ட தொலைபேசி ரோவரின் நெட்வொர்க்கில் இருக்க வேண்டும்';

  @override
  String get driveStop => 'நிறுத்து';

  @override
  String get driveHint => 'அழுத்திப் பிடித்து இழுத்து ஓட்டவும்';

  @override
  String obstacleAhead(int cm) {
    return 'முன்னால் தடை · $cm செ.மீ';
  }

  @override
  String obstacleDanger(int cm) {
    return 'தடை மிக அருகில் · $cm செ.மீ';
  }

  @override
  String get obstacleUnavailable => 'தடை எச்சரிக்கைகள் கிடைக்கவில்லை';

  @override
  String get obstacleNoEcho => 'எதிரொலி இல்லை (எல்லைக்குள் எதுவும் இல்லை)';

  @override
  String get roverSettings => 'ரோவர் அமைப்புகள்';

  @override
  String get obstacleStopDistance => 'தடையில் நிற்கும் தூரம்';

  @override
  String get obstacleStopHint => 'இதைவிட அருகில் ஏதாவது இருந்தால் ரோவர் முன்னேறுவதை நிறுத்தும்.';

  @override
  String get controlKey => 'கட்டுப்பாட்டு விசை';

  @override
  String get detailsLive => 'நேரடி நிலை';

  @override
  String get liveDistance => 'தூரம்';

  @override
  String get liveObstacle => 'தடை';

  @override
  String get liveDriving => 'ஓடுகிறது';

  @override
  String get liveAge => 'தரவின் வயது';

  @override
  String get liveSource => 'மூலம்';

  @override
  String get yes => 'ஆம்';

  @override
  String get no => 'இல்லை';

  @override
  String get sourceRover => 'ரோவர் (நேரடி)';

  @override
  String get sourceBackend => 'சர்வர்';

  @override
  String get driveFailed => 'ஓட்டும் கட்டளையை அனுப்ப முடியவில்லை';

  @override
  String get voiceListen => 'கேளுங்கள்';

  @override
  String get voiceStop => 'நிறுத்து';

  @override
  String get voiceNothingToRead => 'படிக்க திரையில் இன்னும் தகவல் இல்லை.';

  @override
  String get voiceUnavailable => 'குரல் உதவியாளர் இப்போது கிடைக்கவில்லை.';
}
