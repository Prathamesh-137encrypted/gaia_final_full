// ignore: unused_import
import 'package:intl/intl.dart' as intl;
import 'app_localizations.dart';

// ignore_for_file: type=lint

/// The translations for English (`en`).
class AppL10nEn extends AppL10n {
  AppL10nEn([String locale = 'en']) : super(locale);

  @override
  String get appName => 'GAIA';

  @override
  String get tagline => 'Your farm, understood.';

  @override
  String get ok => 'OK';

  @override
  String get cancel => 'Cancel';

  @override
  String get retry => 'Retry';

  @override
  String get close => 'Close';

  @override
  String get save => 'Save';

  @override
  String get copy => 'Copy';

  @override
  String get copied => 'Copied';

  @override
  String get done => 'Done';

  @override
  String get details => 'Details';

  @override
  String get loading => 'Loading…';

  @override
  String get errorGeneric => 'Something went wrong. Please try again.';

  @override
  String get errorNetwork => 'Can\'t reach the server. Check your connection.';

  @override
  String get errorSessionExpired => 'Session expired. Please sign in again.';

  @override
  String get emptyNothingYet => 'Nothing here yet';

  @override
  String get logout => 'Log out';

  @override
  String get confirmLogout => 'Log out of GAIA?';

  @override
  String get signIn => 'Sign in';

  @override
  String get signUp => 'Sign up';

  @override
  String get usernameOrPhone => 'Username or phone';

  @override
  String get password => 'Password';

  @override
  String get forgotPassword => 'Forgot password?';

  @override
  String get fullName => 'Full name';

  @override
  String get phone => 'Phone number';

  @override
  String get language => 'Language';

  @override
  String get chooseLanguage => 'Choose your language';

  @override
  String get createAccount => 'Create account';

  @override
  String get haveAccount => 'Already registered? Sign in';

  @override
  String get noAccount => 'New here? Sign up';

  @override
  String get validationRequired => 'Required';

  @override
  String get validationPhone => 'Enter a valid phone number';

  @override
  String get validationPasswordShort => 'At least 8 characters';

  @override
  String get validationUsernameRule => 'Start with a letter, 3–24 letters, digits or _';

  @override
  String get usernameTaken => 'Username already taken';

  @override
  String get usernameAvailable => 'Username is available';

  @override
  String get invalidCredentials => 'Wrong username/phone or password';

  @override
  String get waitingApprovalTitle => 'Waiting for approval';

  @override
  String get waitingApprovalBody => 'Your request was sent. You will get a code by SMS once it is approved.';

  @override
  String get requestRejected => 'Your request was not approved.';

  @override
  String get requestExpired => 'The code expired. Please start again.';

  @override
  String get enterOtpTitle => 'Enter the code';

  @override
  String get enterOtpBody => 'Type the 6-digit code from the SMS.';

  @override
  String get otpLabel => 'Code';

  @override
  String get verify => 'Verify';

  @override
  String get otpWrong => 'Wrong code. Try again.';

  @override
  String get setCredentialsTitle => 'Almost done';

  @override
  String get username => 'Username';

  @override
  String get newPassword => 'New password';

  @override
  String get confirmPassword => 'Confirm password';

  @override
  String get passwordsDontMatch => 'Passwords don\'t match';

  @override
  String get resetPassword => 'Reset password';

  @override
  String get resetBody => 'Enter your phone number. After approval you will get a code by SMS.';

  @override
  String get sendRequest => 'Send request';

  @override
  String get serverUrl => 'Server address';

  @override
  String get serverUrlHint => 'http://192.168.1.10:8000';

  @override
  String get settings => 'Settings';

  @override
  String get tabHome => 'Home';

  @override
  String get tabAsk => 'Ask';

  @override
  String get tabDiagnose => 'Diagnose';

  @override
  String get tabRover => 'Rover';

  @override
  String get roverOnline => 'Rover online';

  @override
  String get roverOffline => 'Rover offline';

  @override
  String lastSeen(String time) {
    return 'Last seen $time';
  }

  @override
  String get sessionRunning => 'Session running';

  @override
  String get quickAsk => 'Ask GAIA';

  @override
  String get quickDiagnose => 'Diagnose';

  @override
  String get quickNote => 'Add note';

  @override
  String get noteHint => 'Write a note about your farm';

  @override
  String get noteSaved => 'Note saved';

  @override
  String get today => 'Today';

  @override
  String get noSensorData => 'No readings yet';

  @override
  String get noSensorDataHint => 'Switch the rover on to start collecting data.';

  @override
  String get systemStatus => 'System status';

  @override
  String get sensorTemperature => 'Temperature';

  @override
  String get sensorHumidity => 'Humidity';

  @override
  String get sensorSoilMoisture => 'Soil moisture';

  @override
  String get sensorSoilMoistureAdc => 'Soil probe (raw)';

  @override
  String get sensorMq5 => 'Gas MQ5';

  @override
  String get sensorMq6 => 'Gas MQ6';

  @override
  String get bandCold => 'Cold';

  @override
  String get bandCool => 'Cool';

  @override
  String get bandComfortable => 'Comfortable';

  @override
  String get bandHot => 'Hot';

  @override
  String get bandVeryHot => 'Very hot';

  @override
  String get bandVeryDryAir => 'Very dry air';

  @override
  String get bandModerate => 'Moderate';

  @override
  String get bandHumid => 'Humid';

  @override
  String get bandVeryHumid => 'Very humid';

  @override
  String get bandDry => 'Dry';

  @override
  String get bandAdequate => 'Adequate';

  @override
  String get bandMoist => 'Moist';

  @override
  String get bandSaturated => 'Saturated';

  @override
  String get bandBaseline => 'Baseline';

  @override
  String get bandElevated => 'Elevated';

  @override
  String get bandHigh => 'High';

  @override
  String get bandUnknown => '—';

  @override
  String get noteRoverIdle => 'The rover is idle. Switch it on to collect readings.';

  @override
  String get noteNoDataToday => 'No readings recorded today yet.';

  @override
  String noteSoilDry(String value) {
    return 'Soil is dry ($value%). Irrigation may be needed soon.';
  }

  @override
  String noteSoilSaturated(String value) {
    return 'Soil is saturated ($value%). Watch for waterlogging.';
  }

  @override
  String noteHumidityHigh(String value) {
    return 'Humidity is high ($value%). Watch leaves for fungal signs.';
  }

  @override
  String noteGasElevated(String sensor, String value) {
    return '$sensor gas index is elevated ($value).';
  }

  @override
  String noteHeat(String value) {
    return 'It is hot ($value°C). Heat stress is possible.';
  }

  @override
  String get noteAllGood => 'Conditions look normal today.';

  @override
  String get noteSessionRunning => 'A rover session is running now.';

  @override
  String get coverageRecorded => 'Recorded';

  @override
  String get coverageOff => 'Switched off';

  @override
  String get coverageNoReading => 'No reading';

  @override
  String get coverageOffline => 'Offline';

  @override
  String get coverageUnknown => 'Unknown';

  @override
  String get askHint => 'Ask about your farm, crops or schemes';

  @override
  String get askEmptyTitle => 'Ask GAIA anything';

  @override
  String get askEmptyBody => 'Your sensors, crops, weather, nearby shops and government schemes.';

  @override
  String get suggestion1 => 'How was my soil moisture yesterday?';

  @override
  String get suggestion2 => 'Any unusual gas readings this week?';

  @override
  String get suggestion3 => 'Which subsidies can I get for drip irrigation?';

  @override
  String get stageTranslating => 'Translating…';

  @override
  String get stagePlanning => 'Thinking…';

  @override
  String get stageQuerying => 'Checking your farm data…';

  @override
  String get stageSearching => 'Searching…';

  @override
  String get stageWriting => 'Writing the answer…';

  @override
  String get chatHistory => 'Conversations';

  @override
  String get newChat => 'New chat';

  @override
  String get noChats => 'No conversations yet';

  @override
  String get send => 'Send';

  @override
  String get badgeFarmData => 'Farm data';

  @override
  String get badgeKnowledge => 'Farm notes';

  @override
  String get badgeWeb => 'Web';

  @override
  String get badgePolicy => 'Policy';

  @override
  String get badgeWeather => 'Weather';

  @override
  String get badgeShops => 'Shops';

  @override
  String get badgeGeneral => 'General';

  @override
  String get badgePartial => 'Partial';

  @override
  String get badgeTranslated => 'Translated';

  @override
  String get badgeCloudFallback => 'Cloud model';

  @override
  String get badgeAiVision => 'AI vision';

  @override
  String get askUnavailable => 'The assistant is unavailable right now.';

  @override
  String get askPartial => 'Numbers are shown, but the explanation could not be written.';

  @override
  String get diagTitle => 'Diagnose a plant';

  @override
  String get diagTakePhoto => 'Camera';

  @override
  String get diagGallery => 'Gallery';

  @override
  String get diagFromRover => 'From rover';

  @override
  String get diagCropHint => 'Crop (optional)';

  @override
  String get diagAnalyze => 'Analyze';

  @override
  String get diagAnalyzing => 'Analyzing photo…';

  @override
  String get diagNoImage => 'Add a clear photo of one leaf';

  @override
  String get diagResult => 'Result';

  @override
  String get diagFailed => 'The diagnosis failed. Try another photo.';

  @override
  String get diagNotPlant => 'This doesn\'t look like a plant photo.';

  @override
  String get diagHistory => 'Recent diagnoses';

  @override
  String get diagEvidence => 'What was seen';

  @override
  String get diagEnvironment => 'Farm conditions';

  @override
  String get diagContextNote => 'Conditions are context only. They do not prove the cause.';

  @override
  String get diagDisclaimer => 'A possibility, not a certainty. Confirm with an expert.';

  @override
  String get healthHealthy => 'Healthy';

  @override
  String get healthUnhealthy => 'Unhealthy';

  @override
  String get healthUncertain => 'Uncertain';

  @override
  String get confidenceRough => 'Rough confidence';

  @override
  String get confidenceCaveat => 'Uncalibrated indicator';

  @override
  String get severityLow => 'Low';

  @override
  String get severityModerate => 'Moderate';

  @override
  String get severityHigh => 'High';

  @override
  String get severityUnknown => 'Unknown';

  @override
  String get roverTitle => 'Rover';

  @override
  String get roverPreviewWaiting => 'Waiting for the camera…';

  @override
  String get switchSoil => 'Soil probe';

  @override
  String get switchSoilHint => 'On when the probe is in the soil';

  @override
  String get switchMq5 => 'Gas sensor MQ5';

  @override
  String get switchMq6 => 'Gas sensor MQ6';

  @override
  String get switchMqHint => 'Powered only when on, to save battery';

  @override
  String warmingUp(int seconds) {
    return 'Warming up · ${seconds}s';
  }

  @override
  String get capture => 'Capture photo';

  @override
  String get captureWaiting => 'Capturing…';

  @override
  String get captureExpired => 'Capture timed out. Try again.';

  @override
  String get useForDiagnosis => 'Use for diagnosis';

  @override
  String get roverNoDevice => 'No rover is linked to your farm yet.';

  @override
  String get profileTitle => 'Profile';

  @override
  String get theme => 'Theme';

  @override
  String get themeSystem => 'System';

  @override
  String get themeLight => 'Light';

  @override
  String get themeDark => 'Dark';

  @override
  String get farm => 'Farm';

  @override
  String get farmName => 'Farm name';

  @override
  String get farmState => 'State';

  @override
  String get farmDistrict => 'District';

  @override
  String get saved => 'Saved';

  @override
  String get admin => 'Admin';

  @override
  String get adminLoginTitle => 'Admin sign in';

  @override
  String get adminUsername => 'Admin username';

  @override
  String get adminPassword => 'Admin password';

  @override
  String get adminDashboard => 'Admin';

  @override
  String get statActiveUsers => 'Active users';

  @override
  String get statPending => 'Pending';

  @override
  String get statRoversOnline => 'Rovers online';

  @override
  String get adminRequests => 'Requests';

  @override
  String get adminUsers => 'Users';

  @override
  String get adminRovers => 'Rovers';

  @override
  String get sendOtp => 'Send OTP';

  @override
  String get resendOtp => 'Resend OTP';

  @override
  String get otpOpenedSms => 'SMS app opened. Tap send there.';

  @override
  String get reject => 'Reject';

  @override
  String get disable => 'Disable';

  @override
  String get purposeSignup => 'Sign-up';

  @override
  String get purposeReset => 'Password reset';

  @override
  String get statusPending => 'Pending';

  @override
  String get statusSent => 'Code sent';

  @override
  String get statusVerified => 'Verified';

  @override
  String get statusRejected => 'Rejected';

  @override
  String get statusExpired => 'Expired';

  @override
  String get registerRover => 'Register rover';

  @override
  String get roverName => 'Rover name';

  @override
  String get deviceKey => 'Device key';

  @override
  String get deviceKeyOnce => 'Shown only once. Copy it into the rover firmware.';

  @override
  String get adminNoRequests => 'No pending requests';

  @override
  String get adminNoUsers => 'No users yet';

  @override
  String get adminSmsFailed => 'Could not open the SMS app.';

  @override
  String get confirmReject => 'Reject this request?';

  @override
  String get confirmDisable => 'Disable this user?';

  @override
  String get owner => 'Owner';

  @override
  String get detailsAnswer => 'Full answer';

  @override
  String get detailsTools => 'Tools used';

  @override
  String get detailsSources => 'Sources';

  @override
  String get detailsObservations => 'Numbers';

  @override
  String get detailsProvider => 'Model';

  @override
  String get detailsTranslation => 'Translation';

  @override
  String get detailsLatency => 'Time';

  @override
  String get detailsWarnings => 'Warnings';

  @override
  String get detailsRaw => 'Raw data';

  @override
  String get detailsPlanner => 'Plan';

  @override
  String get driveNeedsNetwork => 'Driving needs the phone on the rover\'s network';

  @override
  String get driveStop => 'STOP';

  @override
  String get driveHint => 'Hold and drag to drive';

  @override
  String obstacleAhead(int cm) {
    return 'Obstacle ahead · $cm cm';
  }

  @override
  String obstacleDanger(int cm) {
    return 'Obstacle very close · $cm cm';
  }

  @override
  String get obstacleUnavailable => 'Obstacle alerts unavailable';

  @override
  String get obstacleNoEcho => 'No echo (nothing in range)';

  @override
  String get roverSettings => 'Rover settings';

  @override
  String get obstacleStopDistance => 'Obstacle stop distance';

  @override
  String get obstacleStopHint => 'The rover stops moving forward when something is closer than this.';

  @override
  String get controlKey => 'Control key';

  @override
  String get detailsLive => 'Live status';

  @override
  String get liveDistance => 'Distance';

  @override
  String get liveObstacle => 'Obstacle';

  @override
  String get liveDriving => 'Driving';

  @override
  String get liveAge => 'Data age';

  @override
  String get liveSource => 'Source';

  @override
  String get yes => 'Yes';

  @override
  String get no => 'No';

  @override
  String get sourceRover => 'Rover (direct)';

  @override
  String get sourceBackend => 'Server';

  @override
  String get driveFailed => 'Could not send the drive command';

  @override
  String get voiceListen => 'Listen';

  @override
  String get voiceStop => 'Stop';

  @override
  String get voiceNothingToRead => 'Nothing on screen to read aloud yet.';

  @override
  String get voiceUnavailable => 'Voice assistant is unavailable right now.';
}
