import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:intl/intl.dart' as intl;

import 'app_localizations_en.dart';
import 'app_localizations_hi.dart';
import 'app_localizations_kn.dart';
import 'app_localizations_mr.dart';
import 'app_localizations_ta.dart';

// ignore_for_file: type=lint

/// Callers can lookup localized strings with an instance of AppL10n
/// returned by `AppL10n.of(context)`.
///
/// Applications need to include `AppL10n.delegate()` in their app's
/// `localizationDelegates` list, and the locales they support in the app's
/// `supportedLocales` list. For example:
///
/// ```dart
/// import 'l10n/app_localizations.dart';
///
/// return MaterialApp(
///   localizationsDelegates: AppL10n.localizationsDelegates,
///   supportedLocales: AppL10n.supportedLocales,
///   home: MyApplicationHome(),
/// );
/// ```
///
/// ## Update pubspec.yaml
///
/// Please make sure to update your pubspec.yaml to include the following
/// packages:
///
/// ```yaml
/// dependencies:
///   # Internationalization support.
///   flutter_localizations:
///     sdk: flutter
///   intl: any # Use the pinned version from flutter_localizations
///
///   # Rest of dependencies
/// ```
///
/// ## iOS Applications
///
/// iOS applications define key application metadata, including supported
/// locales, in an Info.plist file that is built into the application bundle.
/// To configure the locales supported by your app, you’ll need to edit this
/// file.
///
/// First, open your project’s ios/Runner.xcworkspace Xcode workspace file.
/// Then, in the Project Navigator, open the Info.plist file under the Runner
/// project’s Runner folder.
///
/// Next, select the Information Property List item, select Add Item from the
/// Editor menu, then select Localizations from the pop-up menu.
///
/// Select and expand the newly-created Localizations item then, for each
/// locale your application supports, add a new item and select the locale
/// you wish to add from the pop-up menu in the Value field. This list should
/// be consistent with the languages listed in the AppL10n.supportedLocales
/// property.
abstract class AppL10n {
  AppL10n(String locale) : localeName = intl.Intl.canonicalizedLocale(locale.toString());

  final String localeName;

  static AppL10n of(BuildContext context) {
    return Localizations.of<AppL10n>(context, AppL10n)!;
  }

  static const LocalizationsDelegate<AppL10n> delegate = _AppL10nDelegate();

  /// A list of this localizations delegate along with the default localizations
  /// delegates.
  ///
  /// Returns a list of localizations delegates containing this delegate along with
  /// GlobalMaterialLocalizations.delegate, GlobalCupertinoLocalizations.delegate,
  /// and GlobalWidgetsLocalizations.delegate.
  ///
  /// Additional delegates can be added by appending to this list in
  /// MaterialApp. This list does not have to be used at all if a custom list
  /// of delegates is preferred or required.
  static const List<LocalizationsDelegate<dynamic>> localizationsDelegates = <LocalizationsDelegate<dynamic>>[
    delegate,
    GlobalMaterialLocalizations.delegate,
    GlobalCupertinoLocalizations.delegate,
    GlobalWidgetsLocalizations.delegate,
  ];

  /// A list of this localizations delegate's supported locales.
  static const List<Locale> supportedLocales = <Locale>[
    Locale('en'),
    Locale('hi'),
    Locale('kn'),
    Locale('mr'),
    Locale('ta')
  ];

  /// No description provided for @appName.
  ///
  /// In en, this message translates to:
  /// **'GAIA'**
  String get appName;

  /// No description provided for @tagline.
  ///
  /// In en, this message translates to:
  /// **'Your farm, understood.'**
  String get tagline;

  /// No description provided for @ok.
  ///
  /// In en, this message translates to:
  /// **'OK'**
  String get ok;

  /// No description provided for @cancel.
  ///
  /// In en, this message translates to:
  /// **'Cancel'**
  String get cancel;

  /// No description provided for @retry.
  ///
  /// In en, this message translates to:
  /// **'Retry'**
  String get retry;

  /// No description provided for @close.
  ///
  /// In en, this message translates to:
  /// **'Close'**
  String get close;

  /// No description provided for @save.
  ///
  /// In en, this message translates to:
  /// **'Save'**
  String get save;

  /// No description provided for @copy.
  ///
  /// In en, this message translates to:
  /// **'Copy'**
  String get copy;

  /// No description provided for @copied.
  ///
  /// In en, this message translates to:
  /// **'Copied'**
  String get copied;

  /// No description provided for @done.
  ///
  /// In en, this message translates to:
  /// **'Done'**
  String get done;

  /// No description provided for @details.
  ///
  /// In en, this message translates to:
  /// **'Details'**
  String get details;

  /// No description provided for @loading.
  ///
  /// In en, this message translates to:
  /// **'Loading…'**
  String get loading;

  /// No description provided for @errorGeneric.
  ///
  /// In en, this message translates to:
  /// **'Something went wrong. Please try again.'**
  String get errorGeneric;

  /// No description provided for @errorNetwork.
  ///
  /// In en, this message translates to:
  /// **'Can\'t reach the server. Check your connection.'**
  String get errorNetwork;

  /// No description provided for @errorSessionExpired.
  ///
  /// In en, this message translates to:
  /// **'Session expired. Please sign in again.'**
  String get errorSessionExpired;

  /// No description provided for @emptyNothingYet.
  ///
  /// In en, this message translates to:
  /// **'Nothing here yet'**
  String get emptyNothingYet;

  /// No description provided for @logout.
  ///
  /// In en, this message translates to:
  /// **'Log out'**
  String get logout;

  /// No description provided for @confirmLogout.
  ///
  /// In en, this message translates to:
  /// **'Log out of GAIA?'**
  String get confirmLogout;

  /// No description provided for @signIn.
  ///
  /// In en, this message translates to:
  /// **'Sign in'**
  String get signIn;

  /// No description provided for @signUp.
  ///
  /// In en, this message translates to:
  /// **'Sign up'**
  String get signUp;

  /// No description provided for @usernameOrPhone.
  ///
  /// In en, this message translates to:
  /// **'Username or phone'**
  String get usernameOrPhone;

  /// No description provided for @password.
  ///
  /// In en, this message translates to:
  /// **'Password'**
  String get password;

  /// No description provided for @forgotPassword.
  ///
  /// In en, this message translates to:
  /// **'Forgot password?'**
  String get forgotPassword;

  /// No description provided for @fullName.
  ///
  /// In en, this message translates to:
  /// **'Full name'**
  String get fullName;

  /// No description provided for @phone.
  ///
  /// In en, this message translates to:
  /// **'Phone number'**
  String get phone;

  /// No description provided for @language.
  ///
  /// In en, this message translates to:
  /// **'Language'**
  String get language;

  /// No description provided for @chooseLanguage.
  ///
  /// In en, this message translates to:
  /// **'Choose your language'**
  String get chooseLanguage;

  /// No description provided for @createAccount.
  ///
  /// In en, this message translates to:
  /// **'Create account'**
  String get createAccount;

  /// No description provided for @haveAccount.
  ///
  /// In en, this message translates to:
  /// **'Already registered? Sign in'**
  String get haveAccount;

  /// No description provided for @noAccount.
  ///
  /// In en, this message translates to:
  /// **'New here? Sign up'**
  String get noAccount;

  /// No description provided for @validationRequired.
  ///
  /// In en, this message translates to:
  /// **'Required'**
  String get validationRequired;

  /// No description provided for @validationPhone.
  ///
  /// In en, this message translates to:
  /// **'Enter a valid phone number'**
  String get validationPhone;

  /// No description provided for @validationPasswordShort.
  ///
  /// In en, this message translates to:
  /// **'At least 8 characters'**
  String get validationPasswordShort;

  /// No description provided for @validationUsernameRule.
  ///
  /// In en, this message translates to:
  /// **'Start with a letter, 3–24 letters, digits or _'**
  String get validationUsernameRule;

  /// No description provided for @usernameTaken.
  ///
  /// In en, this message translates to:
  /// **'Username already taken'**
  String get usernameTaken;

  /// No description provided for @usernameAvailable.
  ///
  /// In en, this message translates to:
  /// **'Username is available'**
  String get usernameAvailable;

  /// No description provided for @invalidCredentials.
  ///
  /// In en, this message translates to:
  /// **'Wrong username/phone or password'**
  String get invalidCredentials;

  /// No description provided for @waitingApprovalTitle.
  ///
  /// In en, this message translates to:
  /// **'Waiting for approval'**
  String get waitingApprovalTitle;

  /// No description provided for @waitingApprovalBody.
  ///
  /// In en, this message translates to:
  /// **'Your request was sent. You will get a code by SMS once it is approved.'**
  String get waitingApprovalBody;

  /// No description provided for @requestRejected.
  ///
  /// In en, this message translates to:
  /// **'Your request was not approved.'**
  String get requestRejected;

  /// No description provided for @requestExpired.
  ///
  /// In en, this message translates to:
  /// **'The code expired. Please start again.'**
  String get requestExpired;

  /// No description provided for @enterOtpTitle.
  ///
  /// In en, this message translates to:
  /// **'Enter the code'**
  String get enterOtpTitle;

  /// No description provided for @enterOtpBody.
  ///
  /// In en, this message translates to:
  /// **'Type the 6-digit code from the SMS.'**
  String get enterOtpBody;

  /// No description provided for @otpLabel.
  ///
  /// In en, this message translates to:
  /// **'Code'**
  String get otpLabel;

  /// No description provided for @verify.
  ///
  /// In en, this message translates to:
  /// **'Verify'**
  String get verify;

  /// No description provided for @otpWrong.
  ///
  /// In en, this message translates to:
  /// **'Wrong code. Try again.'**
  String get otpWrong;

  /// No description provided for @setCredentialsTitle.
  ///
  /// In en, this message translates to:
  /// **'Almost done'**
  String get setCredentialsTitle;

  /// No description provided for @username.
  ///
  /// In en, this message translates to:
  /// **'Username'**
  String get username;

  /// No description provided for @newPassword.
  ///
  /// In en, this message translates to:
  /// **'New password'**
  String get newPassword;

  /// No description provided for @confirmPassword.
  ///
  /// In en, this message translates to:
  /// **'Confirm password'**
  String get confirmPassword;

  /// No description provided for @passwordsDontMatch.
  ///
  /// In en, this message translates to:
  /// **'Passwords don\'t match'**
  String get passwordsDontMatch;

  /// No description provided for @resetPassword.
  ///
  /// In en, this message translates to:
  /// **'Reset password'**
  String get resetPassword;

  /// No description provided for @resetBody.
  ///
  /// In en, this message translates to:
  /// **'Enter your phone number. After approval you will get a code by SMS.'**
  String get resetBody;

  /// No description provided for @sendRequest.
  ///
  /// In en, this message translates to:
  /// **'Send request'**
  String get sendRequest;

  /// No description provided for @serverUrl.
  ///
  /// In en, this message translates to:
  /// **'Server address'**
  String get serverUrl;

  /// No description provided for @serverUrlHint.
  ///
  /// In en, this message translates to:
  /// **'http://192.168.1.10:8000'**
  String get serverUrlHint;

  /// No description provided for @settings.
  ///
  /// In en, this message translates to:
  /// **'Settings'**
  String get settings;

  /// No description provided for @tabHome.
  ///
  /// In en, this message translates to:
  /// **'Home'**
  String get tabHome;

  /// No description provided for @tabAsk.
  ///
  /// In en, this message translates to:
  /// **'Ask'**
  String get tabAsk;

  /// No description provided for @tabDiagnose.
  ///
  /// In en, this message translates to:
  /// **'Diagnose'**
  String get tabDiagnose;

  /// No description provided for @tabRover.
  ///
  /// In en, this message translates to:
  /// **'Rover'**
  String get tabRover;

  /// No description provided for @roverOnline.
  ///
  /// In en, this message translates to:
  /// **'Rover online'**
  String get roverOnline;

  /// No description provided for @roverOffline.
  ///
  /// In en, this message translates to:
  /// **'Rover offline'**
  String get roverOffline;

  /// No description provided for @lastSeen.
  ///
  /// In en, this message translates to:
  /// **'Last seen {time}'**
  String lastSeen(String time);

  /// No description provided for @sessionRunning.
  ///
  /// In en, this message translates to:
  /// **'Session running'**
  String get sessionRunning;

  /// No description provided for @quickAsk.
  ///
  /// In en, this message translates to:
  /// **'Ask GAIA'**
  String get quickAsk;

  /// No description provided for @quickDiagnose.
  ///
  /// In en, this message translates to:
  /// **'Diagnose'**
  String get quickDiagnose;

  /// No description provided for @quickNote.
  ///
  /// In en, this message translates to:
  /// **'Add note'**
  String get quickNote;

  /// No description provided for @noteHint.
  ///
  /// In en, this message translates to:
  /// **'Write a note about your farm'**
  String get noteHint;

  /// No description provided for @noteSaved.
  ///
  /// In en, this message translates to:
  /// **'Note saved'**
  String get noteSaved;

  /// No description provided for @today.
  ///
  /// In en, this message translates to:
  /// **'Today'**
  String get today;

  /// No description provided for @noSensorData.
  ///
  /// In en, this message translates to:
  /// **'No readings yet'**
  String get noSensorData;

  /// No description provided for @noSensorDataHint.
  ///
  /// In en, this message translates to:
  /// **'Switch the rover on to start collecting data.'**
  String get noSensorDataHint;

  /// No description provided for @systemStatus.
  ///
  /// In en, this message translates to:
  /// **'System status'**
  String get systemStatus;

  /// No description provided for @sensorTemperature.
  ///
  /// In en, this message translates to:
  /// **'Temperature'**
  String get sensorTemperature;

  /// No description provided for @sensorHumidity.
  ///
  /// In en, this message translates to:
  /// **'Humidity'**
  String get sensorHumidity;

  /// No description provided for @sensorSoilMoisture.
  ///
  /// In en, this message translates to:
  /// **'Soil moisture'**
  String get sensorSoilMoisture;

  /// No description provided for @sensorSoilMoistureAdc.
  ///
  /// In en, this message translates to:
  /// **'Soil probe (raw)'**
  String get sensorSoilMoistureAdc;

  /// No description provided for @sensorMq5.
  ///
  /// In en, this message translates to:
  /// **'Gas MQ5'**
  String get sensorMq5;

  /// No description provided for @sensorMq6.
  ///
  /// In en, this message translates to:
  /// **'Gas MQ6'**
  String get sensorMq6;

  /// No description provided for @bandCold.
  ///
  /// In en, this message translates to:
  /// **'Cold'**
  String get bandCold;

  /// No description provided for @bandCool.
  ///
  /// In en, this message translates to:
  /// **'Cool'**
  String get bandCool;

  /// No description provided for @bandComfortable.
  ///
  /// In en, this message translates to:
  /// **'Comfortable'**
  String get bandComfortable;

  /// No description provided for @bandHot.
  ///
  /// In en, this message translates to:
  /// **'Hot'**
  String get bandHot;

  /// No description provided for @bandVeryHot.
  ///
  /// In en, this message translates to:
  /// **'Very hot'**
  String get bandVeryHot;

  /// No description provided for @bandVeryDryAir.
  ///
  /// In en, this message translates to:
  /// **'Very dry air'**
  String get bandVeryDryAir;

  /// No description provided for @bandModerate.
  ///
  /// In en, this message translates to:
  /// **'Moderate'**
  String get bandModerate;

  /// No description provided for @bandHumid.
  ///
  /// In en, this message translates to:
  /// **'Humid'**
  String get bandHumid;

  /// No description provided for @bandVeryHumid.
  ///
  /// In en, this message translates to:
  /// **'Very humid'**
  String get bandVeryHumid;

  /// No description provided for @bandDry.
  ///
  /// In en, this message translates to:
  /// **'Dry'**
  String get bandDry;

  /// No description provided for @bandAdequate.
  ///
  /// In en, this message translates to:
  /// **'Adequate'**
  String get bandAdequate;

  /// No description provided for @bandMoist.
  ///
  /// In en, this message translates to:
  /// **'Moist'**
  String get bandMoist;

  /// No description provided for @bandSaturated.
  ///
  /// In en, this message translates to:
  /// **'Saturated'**
  String get bandSaturated;

  /// No description provided for @bandBaseline.
  ///
  /// In en, this message translates to:
  /// **'Baseline'**
  String get bandBaseline;

  /// No description provided for @bandElevated.
  ///
  /// In en, this message translates to:
  /// **'Elevated'**
  String get bandElevated;

  /// No description provided for @bandHigh.
  ///
  /// In en, this message translates to:
  /// **'High'**
  String get bandHigh;

  /// No description provided for @bandUnknown.
  ///
  /// In en, this message translates to:
  /// **'—'**
  String get bandUnknown;

  /// No description provided for @noteRoverIdle.
  ///
  /// In en, this message translates to:
  /// **'The rover is idle. Switch it on to collect readings.'**
  String get noteRoverIdle;

  /// No description provided for @noteNoDataToday.
  ///
  /// In en, this message translates to:
  /// **'No readings recorded today yet.'**
  String get noteNoDataToday;

  /// No description provided for @noteSoilDry.
  ///
  /// In en, this message translates to:
  /// **'Soil is dry ({value}%). Irrigation may be needed soon.'**
  String noteSoilDry(String value);

  /// No description provided for @noteSoilSaturated.
  ///
  /// In en, this message translates to:
  /// **'Soil is saturated ({value}%). Watch for waterlogging.'**
  String noteSoilSaturated(String value);

  /// No description provided for @noteHumidityHigh.
  ///
  /// In en, this message translates to:
  /// **'Humidity is high ({value}%). Watch leaves for fungal signs.'**
  String noteHumidityHigh(String value);

  /// No description provided for @noteGasElevated.
  ///
  /// In en, this message translates to:
  /// **'{sensor} gas index is elevated ({value}).'**
  String noteGasElevated(String sensor, String value);

  /// No description provided for @noteHeat.
  ///
  /// In en, this message translates to:
  /// **'It is hot ({value}°C). Heat stress is possible.'**
  String noteHeat(String value);

  /// No description provided for @noteAllGood.
  ///
  /// In en, this message translates to:
  /// **'Conditions look normal today.'**
  String get noteAllGood;

  /// No description provided for @noteSessionRunning.
  ///
  /// In en, this message translates to:
  /// **'A rover session is running now.'**
  String get noteSessionRunning;

  /// No description provided for @coverageRecorded.
  ///
  /// In en, this message translates to:
  /// **'Recorded'**
  String get coverageRecorded;

  /// No description provided for @coverageOff.
  ///
  /// In en, this message translates to:
  /// **'Switched off'**
  String get coverageOff;

  /// No description provided for @coverageNoReading.
  ///
  /// In en, this message translates to:
  /// **'No reading'**
  String get coverageNoReading;

  /// No description provided for @coverageOffline.
  ///
  /// In en, this message translates to:
  /// **'Offline'**
  String get coverageOffline;

  /// No description provided for @coverageUnknown.
  ///
  /// In en, this message translates to:
  /// **'Unknown'**
  String get coverageUnknown;

  /// No description provided for @askHint.
  ///
  /// In en, this message translates to:
  /// **'Ask about your farm, crops or schemes'**
  String get askHint;

  /// No description provided for @askEmptyTitle.
  ///
  /// In en, this message translates to:
  /// **'Ask GAIA anything'**
  String get askEmptyTitle;

  /// No description provided for @askEmptyBody.
  ///
  /// In en, this message translates to:
  /// **'Your sensors, crops, weather, nearby shops and government schemes.'**
  String get askEmptyBody;

  /// No description provided for @suggestion1.
  ///
  /// In en, this message translates to:
  /// **'How was my soil moisture yesterday?'**
  String get suggestion1;

  /// No description provided for @suggestion2.
  ///
  /// In en, this message translates to:
  /// **'Any unusual gas readings this week?'**
  String get suggestion2;

  /// No description provided for @suggestion3.
  ///
  /// In en, this message translates to:
  /// **'Which subsidies can I get for drip irrigation?'**
  String get suggestion3;

  /// No description provided for @stageTranslating.
  ///
  /// In en, this message translates to:
  /// **'Translating…'**
  String get stageTranslating;

  /// No description provided for @stagePlanning.
  ///
  /// In en, this message translates to:
  /// **'Thinking…'**
  String get stagePlanning;

  /// No description provided for @stageQuerying.
  ///
  /// In en, this message translates to:
  /// **'Checking your farm data…'**
  String get stageQuerying;

  /// No description provided for @stageSearching.
  ///
  /// In en, this message translates to:
  /// **'Searching…'**
  String get stageSearching;

  /// No description provided for @stageWriting.
  ///
  /// In en, this message translates to:
  /// **'Writing the answer…'**
  String get stageWriting;

  /// No description provided for @chatHistory.
  ///
  /// In en, this message translates to:
  /// **'Conversations'**
  String get chatHistory;

  /// No description provided for @newChat.
  ///
  /// In en, this message translates to:
  /// **'New chat'**
  String get newChat;

  /// No description provided for @noChats.
  ///
  /// In en, this message translates to:
  /// **'No conversations yet'**
  String get noChats;

  /// No description provided for @send.
  ///
  /// In en, this message translates to:
  /// **'Send'**
  String get send;

  /// No description provided for @badgeFarmData.
  ///
  /// In en, this message translates to:
  /// **'Farm data'**
  String get badgeFarmData;

  /// No description provided for @badgeKnowledge.
  ///
  /// In en, this message translates to:
  /// **'Farm notes'**
  String get badgeKnowledge;

  /// No description provided for @badgeWeb.
  ///
  /// In en, this message translates to:
  /// **'Web'**
  String get badgeWeb;

  /// No description provided for @badgePolicy.
  ///
  /// In en, this message translates to:
  /// **'Policy'**
  String get badgePolicy;

  /// No description provided for @badgeWeather.
  ///
  /// In en, this message translates to:
  /// **'Weather'**
  String get badgeWeather;

  /// No description provided for @badgeShops.
  ///
  /// In en, this message translates to:
  /// **'Shops'**
  String get badgeShops;

  /// No description provided for @badgeGeneral.
  ///
  /// In en, this message translates to:
  /// **'General'**
  String get badgeGeneral;

  /// No description provided for @badgePartial.
  ///
  /// In en, this message translates to:
  /// **'Partial'**
  String get badgePartial;

  /// No description provided for @badgeTranslated.
  ///
  /// In en, this message translates to:
  /// **'Translated'**
  String get badgeTranslated;

  /// No description provided for @badgeCloudFallback.
  ///
  /// In en, this message translates to:
  /// **'Cloud model'**
  String get badgeCloudFallback;

  /// No description provided for @badgeAiVision.
  ///
  /// In en, this message translates to:
  /// **'AI vision'**
  String get badgeAiVision;

  /// No description provided for @askUnavailable.
  ///
  /// In en, this message translates to:
  /// **'The assistant is unavailable right now.'**
  String get askUnavailable;

  /// No description provided for @askPartial.
  ///
  /// In en, this message translates to:
  /// **'Numbers are shown, but the explanation could not be written.'**
  String get askPartial;

  /// No description provided for @diagTitle.
  ///
  /// In en, this message translates to:
  /// **'Diagnose a plant'**
  String get diagTitle;

  /// No description provided for @diagTakePhoto.
  ///
  /// In en, this message translates to:
  /// **'Camera'**
  String get diagTakePhoto;

  /// No description provided for @diagGallery.
  ///
  /// In en, this message translates to:
  /// **'Gallery'**
  String get diagGallery;

  /// No description provided for @diagFromRover.
  ///
  /// In en, this message translates to:
  /// **'From rover'**
  String get diagFromRover;

  /// No description provided for @diagCropHint.
  ///
  /// In en, this message translates to:
  /// **'Crop (optional)'**
  String get diagCropHint;

  /// No description provided for @diagAnalyze.
  ///
  /// In en, this message translates to:
  /// **'Analyze'**
  String get diagAnalyze;

  /// No description provided for @diagAnalyzing.
  ///
  /// In en, this message translates to:
  /// **'Analyzing photo…'**
  String get diagAnalyzing;

  /// No description provided for @diagNoImage.
  ///
  /// In en, this message translates to:
  /// **'Add a clear photo of one leaf'**
  String get diagNoImage;

  /// No description provided for @diagResult.
  ///
  /// In en, this message translates to:
  /// **'Result'**
  String get diagResult;

  /// No description provided for @diagFailed.
  ///
  /// In en, this message translates to:
  /// **'The diagnosis failed. Try another photo.'**
  String get diagFailed;

  /// No description provided for @diagNotPlant.
  ///
  /// In en, this message translates to:
  /// **'This doesn\'t look like a plant photo.'**
  String get diagNotPlant;

  /// No description provided for @diagHistory.
  ///
  /// In en, this message translates to:
  /// **'Recent diagnoses'**
  String get diagHistory;

  /// No description provided for @diagEvidence.
  ///
  /// In en, this message translates to:
  /// **'What was seen'**
  String get diagEvidence;

  /// No description provided for @diagEnvironment.
  ///
  /// In en, this message translates to:
  /// **'Farm conditions'**
  String get diagEnvironment;

  /// No description provided for @diagContextNote.
  ///
  /// In en, this message translates to:
  /// **'Conditions are context only. They do not prove the cause.'**
  String get diagContextNote;

  /// No description provided for @diagDisclaimer.
  ///
  /// In en, this message translates to:
  /// **'A possibility, not a certainty. Confirm with an expert.'**
  String get diagDisclaimer;

  /// No description provided for @healthHealthy.
  ///
  /// In en, this message translates to:
  /// **'Healthy'**
  String get healthHealthy;

  /// No description provided for @healthUnhealthy.
  ///
  /// In en, this message translates to:
  /// **'Unhealthy'**
  String get healthUnhealthy;

  /// No description provided for @healthUncertain.
  ///
  /// In en, this message translates to:
  /// **'Uncertain'**
  String get healthUncertain;

  /// No description provided for @confidenceRough.
  ///
  /// In en, this message translates to:
  /// **'Rough confidence'**
  String get confidenceRough;

  /// No description provided for @confidenceCaveat.
  ///
  /// In en, this message translates to:
  /// **'Uncalibrated indicator'**
  String get confidenceCaveat;

  /// No description provided for @severityLow.
  ///
  /// In en, this message translates to:
  /// **'Low'**
  String get severityLow;

  /// No description provided for @severityModerate.
  ///
  /// In en, this message translates to:
  /// **'Moderate'**
  String get severityModerate;

  /// No description provided for @severityHigh.
  ///
  /// In en, this message translates to:
  /// **'High'**
  String get severityHigh;

  /// No description provided for @severityUnknown.
  ///
  /// In en, this message translates to:
  /// **'Unknown'**
  String get severityUnknown;

  /// No description provided for @roverTitle.
  ///
  /// In en, this message translates to:
  /// **'Rover'**
  String get roverTitle;

  /// No description provided for @roverPreviewWaiting.
  ///
  /// In en, this message translates to:
  /// **'Waiting for the camera…'**
  String get roverPreviewWaiting;

  /// No description provided for @switchSoil.
  ///
  /// In en, this message translates to:
  /// **'Soil probe'**
  String get switchSoil;

  /// No description provided for @switchSoilHint.
  ///
  /// In en, this message translates to:
  /// **'On when the probe is in the soil'**
  String get switchSoilHint;

  /// No description provided for @switchMq5.
  ///
  /// In en, this message translates to:
  /// **'Gas sensor MQ5'**
  String get switchMq5;

  /// No description provided for @switchMq6.
  ///
  /// In en, this message translates to:
  /// **'Gas sensor MQ6'**
  String get switchMq6;

  /// No description provided for @switchMqHint.
  ///
  /// In en, this message translates to:
  /// **'Powered only when on, to save battery'**
  String get switchMqHint;

  /// No description provided for @warmingUp.
  ///
  /// In en, this message translates to:
  /// **'Warming up · {seconds}s'**
  String warmingUp(int seconds);

  /// No description provided for @capture.
  ///
  /// In en, this message translates to:
  /// **'Capture photo'**
  String get capture;

  /// No description provided for @captureWaiting.
  ///
  /// In en, this message translates to:
  /// **'Capturing…'**
  String get captureWaiting;

  /// No description provided for @captureExpired.
  ///
  /// In en, this message translates to:
  /// **'Capture timed out. Try again.'**
  String get captureExpired;

  /// No description provided for @useForDiagnosis.
  ///
  /// In en, this message translates to:
  /// **'Use for diagnosis'**
  String get useForDiagnosis;

  /// No description provided for @roverNoDevice.
  ///
  /// In en, this message translates to:
  /// **'No rover is linked to your farm yet.'**
  String get roverNoDevice;

  /// No description provided for @profileTitle.
  ///
  /// In en, this message translates to:
  /// **'Profile'**
  String get profileTitle;

  /// No description provided for @theme.
  ///
  /// In en, this message translates to:
  /// **'Theme'**
  String get theme;

  /// No description provided for @themeSystem.
  ///
  /// In en, this message translates to:
  /// **'System'**
  String get themeSystem;

  /// No description provided for @themeLight.
  ///
  /// In en, this message translates to:
  /// **'Light'**
  String get themeLight;

  /// No description provided for @themeDark.
  ///
  /// In en, this message translates to:
  /// **'Dark'**
  String get themeDark;

  /// No description provided for @farm.
  ///
  /// In en, this message translates to:
  /// **'Farm'**
  String get farm;

  /// No description provided for @farmName.
  ///
  /// In en, this message translates to:
  /// **'Farm name'**
  String get farmName;

  /// No description provided for @farmState.
  ///
  /// In en, this message translates to:
  /// **'State'**
  String get farmState;

  /// No description provided for @farmDistrict.
  ///
  /// In en, this message translates to:
  /// **'District'**
  String get farmDistrict;

  /// No description provided for @saved.
  ///
  /// In en, this message translates to:
  /// **'Saved'**
  String get saved;

  /// No description provided for @admin.
  ///
  /// In en, this message translates to:
  /// **'Admin'**
  String get admin;

  /// No description provided for @adminLoginTitle.
  ///
  /// In en, this message translates to:
  /// **'Admin sign in'**
  String get adminLoginTitle;

  /// No description provided for @adminUsername.
  ///
  /// In en, this message translates to:
  /// **'Admin username'**
  String get adminUsername;

  /// No description provided for @adminPassword.
  ///
  /// In en, this message translates to:
  /// **'Admin password'**
  String get adminPassword;

  /// No description provided for @adminDashboard.
  ///
  /// In en, this message translates to:
  /// **'Admin'**
  String get adminDashboard;

  /// No description provided for @statActiveUsers.
  ///
  /// In en, this message translates to:
  /// **'Active users'**
  String get statActiveUsers;

  /// No description provided for @statPending.
  ///
  /// In en, this message translates to:
  /// **'Pending'**
  String get statPending;

  /// No description provided for @statRoversOnline.
  ///
  /// In en, this message translates to:
  /// **'Rovers online'**
  String get statRoversOnline;

  /// No description provided for @adminRequests.
  ///
  /// In en, this message translates to:
  /// **'Requests'**
  String get adminRequests;

  /// No description provided for @adminUsers.
  ///
  /// In en, this message translates to:
  /// **'Users'**
  String get adminUsers;

  /// No description provided for @adminRovers.
  ///
  /// In en, this message translates to:
  /// **'Rovers'**
  String get adminRovers;

  /// No description provided for @sendOtp.
  ///
  /// In en, this message translates to:
  /// **'Send OTP'**
  String get sendOtp;

  /// No description provided for @resendOtp.
  ///
  /// In en, this message translates to:
  /// **'Resend OTP'**
  String get resendOtp;

  /// No description provided for @otpOpenedSms.
  ///
  /// In en, this message translates to:
  /// **'SMS app opened. Tap send there.'**
  String get otpOpenedSms;

  /// No description provided for @reject.
  ///
  /// In en, this message translates to:
  /// **'Reject'**
  String get reject;

  /// No description provided for @disable.
  ///
  /// In en, this message translates to:
  /// **'Disable'**
  String get disable;

  /// No description provided for @purposeSignup.
  ///
  /// In en, this message translates to:
  /// **'Sign-up'**
  String get purposeSignup;

  /// No description provided for @purposeReset.
  ///
  /// In en, this message translates to:
  /// **'Password reset'**
  String get purposeReset;

  /// No description provided for @statusPending.
  ///
  /// In en, this message translates to:
  /// **'Pending'**
  String get statusPending;

  /// No description provided for @statusSent.
  ///
  /// In en, this message translates to:
  /// **'Code sent'**
  String get statusSent;

  /// No description provided for @statusVerified.
  ///
  /// In en, this message translates to:
  /// **'Verified'**
  String get statusVerified;

  /// No description provided for @statusRejected.
  ///
  /// In en, this message translates to:
  /// **'Rejected'**
  String get statusRejected;

  /// No description provided for @statusExpired.
  ///
  /// In en, this message translates to:
  /// **'Expired'**
  String get statusExpired;

  /// No description provided for @registerRover.
  ///
  /// In en, this message translates to:
  /// **'Register rover'**
  String get registerRover;

  /// No description provided for @roverName.
  ///
  /// In en, this message translates to:
  /// **'Rover name'**
  String get roverName;

  /// No description provided for @deviceKey.
  ///
  /// In en, this message translates to:
  /// **'Device key'**
  String get deviceKey;

  /// No description provided for @deviceKeyOnce.
  ///
  /// In en, this message translates to:
  /// **'Shown only once. Copy it into the rover firmware.'**
  String get deviceKeyOnce;

  /// No description provided for @adminNoRequests.
  ///
  /// In en, this message translates to:
  /// **'No pending requests'**
  String get adminNoRequests;

  /// No description provided for @adminNoUsers.
  ///
  /// In en, this message translates to:
  /// **'No users yet'**
  String get adminNoUsers;

  /// No description provided for @adminSmsFailed.
  ///
  /// In en, this message translates to:
  /// **'Could not open the SMS app.'**
  String get adminSmsFailed;

  /// No description provided for @confirmReject.
  ///
  /// In en, this message translates to:
  /// **'Reject this request?'**
  String get confirmReject;

  /// No description provided for @confirmDisable.
  ///
  /// In en, this message translates to:
  /// **'Disable this user?'**
  String get confirmDisable;

  /// No description provided for @owner.
  ///
  /// In en, this message translates to:
  /// **'Owner'**
  String get owner;

  /// No description provided for @detailsAnswer.
  ///
  /// In en, this message translates to:
  /// **'Full answer'**
  String get detailsAnswer;

  /// No description provided for @detailsTools.
  ///
  /// In en, this message translates to:
  /// **'Tools used'**
  String get detailsTools;

  /// No description provided for @detailsSources.
  ///
  /// In en, this message translates to:
  /// **'Sources'**
  String get detailsSources;

  /// No description provided for @detailsObservations.
  ///
  /// In en, this message translates to:
  /// **'Numbers'**
  String get detailsObservations;

  /// No description provided for @detailsProvider.
  ///
  /// In en, this message translates to:
  /// **'Model'**
  String get detailsProvider;

  /// No description provided for @detailsTranslation.
  ///
  /// In en, this message translates to:
  /// **'Translation'**
  String get detailsTranslation;

  /// No description provided for @detailsLatency.
  ///
  /// In en, this message translates to:
  /// **'Time'**
  String get detailsLatency;

  /// No description provided for @detailsWarnings.
  ///
  /// In en, this message translates to:
  /// **'Warnings'**
  String get detailsWarnings;

  /// No description provided for @detailsRaw.
  ///
  /// In en, this message translates to:
  /// **'Raw data'**
  String get detailsRaw;

  /// No description provided for @detailsPlanner.
  ///
  /// In en, this message translates to:
  /// **'Plan'**
  String get detailsPlanner;

  /// No description provided for @driveNeedsNetwork.
  ///
  /// In en, this message translates to:
  /// **'Driving needs the phone on the rover\'s network'**
  String get driveNeedsNetwork;

  /// No description provided for @driveStop.
  ///
  /// In en, this message translates to:
  /// **'STOP'**
  String get driveStop;

  /// No description provided for @driveHint.
  ///
  /// In en, this message translates to:
  /// **'Hold and drag to drive'**
  String get driveHint;

  /// No description provided for @obstacleAhead.
  ///
  /// In en, this message translates to:
  /// **'Obstacle ahead · {cm} cm'**
  String obstacleAhead(int cm);

  /// No description provided for @obstacleDanger.
  ///
  /// In en, this message translates to:
  /// **'Obstacle very close · {cm} cm'**
  String obstacleDanger(int cm);

  /// No description provided for @obstacleUnavailable.
  ///
  /// In en, this message translates to:
  /// **'Obstacle alerts unavailable'**
  String get obstacleUnavailable;

  /// No description provided for @obstacleNoEcho.
  ///
  /// In en, this message translates to:
  /// **'No echo (nothing in range)'**
  String get obstacleNoEcho;

  /// No description provided for @roverSettings.
  ///
  /// In en, this message translates to:
  /// **'Rover settings'**
  String get roverSettings;

  /// No description provided for @obstacleStopDistance.
  ///
  /// In en, this message translates to:
  /// **'Obstacle stop distance'**
  String get obstacleStopDistance;

  /// No description provided for @obstacleStopHint.
  ///
  /// In en, this message translates to:
  /// **'The rover stops moving forward when something is closer than this.'**
  String get obstacleStopHint;

  /// No description provided for @controlKey.
  ///
  /// In en, this message translates to:
  /// **'Control key'**
  String get controlKey;

  /// No description provided for @detailsLive.
  ///
  /// In en, this message translates to:
  /// **'Live status'**
  String get detailsLive;

  /// No description provided for @liveDistance.
  ///
  /// In en, this message translates to:
  /// **'Distance'**
  String get liveDistance;

  /// No description provided for @liveObstacle.
  ///
  /// In en, this message translates to:
  /// **'Obstacle'**
  String get liveObstacle;

  /// No description provided for @liveDriving.
  ///
  /// In en, this message translates to:
  /// **'Driving'**
  String get liveDriving;

  /// No description provided for @liveAge.
  ///
  /// In en, this message translates to:
  /// **'Data age'**
  String get liveAge;

  /// No description provided for @liveSource.
  ///
  /// In en, this message translates to:
  /// **'Source'**
  String get liveSource;

  /// No description provided for @yes.
  ///
  /// In en, this message translates to:
  /// **'Yes'**
  String get yes;

  /// No description provided for @no.
  ///
  /// In en, this message translates to:
  /// **'No'**
  String get no;

  /// No description provided for @sourceRover.
  ///
  /// In en, this message translates to:
  /// **'Rover (direct)'**
  String get sourceRover;

  /// No description provided for @sourceBackend.
  ///
  /// In en, this message translates to:
  /// **'Server'**
  String get sourceBackend;

  /// No description provided for @driveFailed.
  ///
  /// In en, this message translates to:
  /// **'Could not send the drive command'**
  String get driveFailed;

  /// No description provided for @voiceListen.
  ///
  /// In en, this message translates to:
  /// **'Listen'**
  String get voiceListen;

  /// No description provided for @voiceStop.
  ///
  /// In en, this message translates to:
  /// **'Stop'**
  String get voiceStop;

  /// No description provided for @voiceNothingToRead.
  ///
  /// In en, this message translates to:
  /// **'Nothing on screen to read aloud yet.'**
  String get voiceNothingToRead;

  /// No description provided for @voiceUnavailable.
  ///
  /// In en, this message translates to:
  /// **'Voice assistant is unavailable right now.'**
  String get voiceUnavailable;
}

class _AppL10nDelegate extends LocalizationsDelegate<AppL10n> {
  const _AppL10nDelegate();

  @override
  Future<AppL10n> load(Locale locale) {
    return SynchronousFuture<AppL10n>(lookupAppL10n(locale));
  }

  @override
  bool isSupported(Locale locale) => <String>['en', 'hi', 'kn', 'mr', 'ta'].contains(locale.languageCode);

  @override
  bool shouldReload(_AppL10nDelegate old) => false;
}

AppL10n lookupAppL10n(Locale locale) {


  // Lookup logic when only language code is specified.
  switch (locale.languageCode) {
    case 'en': return AppL10nEn();
    case 'hi': return AppL10nHi();
    case 'kn': return AppL10nKn();
    case 'mr': return AppL10nMr();
    case 'ta': return AppL10nTa();
  }

  throw FlutterError(
    'AppL10n.delegate failed to load unsupported locale "$locale". This is likely '
    'an issue with the localizations generation tool. Please file an issue '
    'on GitHub with a reproducible sample app and the gen-l10n configuration '
    'that was used.'
  );
}
