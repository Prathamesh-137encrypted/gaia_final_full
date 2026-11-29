import 'json_utils.dart';

const supportedLanguages = ['en', 'hi', 'mr', 'ta', 'kn'];

/// Native names shown in the language picker (never translated).
const languageNativeNames = <String, String>{
  'en': 'English',
  'hi': 'हिन्दी',
  'mr': 'मराठी',
  'ta': 'தமிழ்',
  'kn': 'ಕನ್ನಡ',
};

class User {
  const User({
    required this.id,
    required this.name,
    required this.username,
    required this.phone,
    this.language = 'en',
    this.theme = 'system',
  });
  final String id;
  final String name;
  final String username;
  final String phone;
  final String language;
  final String theme;

  factory User.fromJson(Map<String, dynamic> j) => User(
        id: asString(j['id']),
        name: asString(j['name']),
        username: asString(j['username']),
        phone: asString(j['phone']),
        language: supportedLanguages.contains(j['language']) ? j['language'] as String : 'en',
        theme: asString(j['theme'], 'system'),
      );
}

class Farm {
  const Farm({
    this.id = '',
    this.name = '',
    this.state,
    this.district,
    this.timezone,
    this.lat,
    this.lon,
  });
  final String id;
  final String name;
  final String? state;
  final String? district;
  final String? timezone;
  final double? lat;
  final double? lon;

  factory Farm.fromJson(Object? raw) {
    final j = asMap(raw);
    return Farm(
      id: asString(j['id']),
      name: asString(j['name']),
      state: asStringOrNull(j['state']),
      district: asStringOrNull(j['district']),
      timezone: asStringOrNull(j['timezone']),
      lat: asDoubleOrNull(j['lat']),
      lon: asDoubleOrNull(j['lon']),
    );
  }
}

class Profile {
  const Profile({required this.user, required this.farm});
  final User user;
  final Farm farm;

  factory Profile.fromJson(Map<String, dynamic> j) =>
      Profile(user: User.fromJson(asMap(j['user'])), farm: Farm.fromJson(j['farm']));
}

class AuthTokens {
  const AuthTokens({required this.access, required this.refresh});
  final String access;
  final String refresh;
}

class AuthResult {
  const AuthResult({required this.tokens, required this.user});
  final AuthTokens tokens;
  final User user;

  factory AuthResult.fromJson(Map<String, dynamic> j) => AuthResult(
        tokens: AuthTokens(
          access: asString(j['access_token']),
          refresh: asString(j['refresh_token']),
        ),
        user: User.fromJson(asMap(j['user'])),
      );
}

/// Sign-up / reset request lifecycle: pending -> sent -> verified | rejected | expired.
enum RequestStatus { pending, sent, verified, rejected, expired }

RequestStatus parseRequestStatus(Object? v) {
  switch (asString(v)) {
    case 'sent':
      return RequestStatus.sent;
    case 'verified':
      return RequestStatus.verified;
    case 'rejected':
      return RequestStatus.rejected;
    case 'expired':
      return RequestStatus.expired;
    default:
      return RequestStatus.pending;
  }
}

class SignupRequest {
  const SignupRequest({required this.requestId, required this.status, this.expiresAt});
  final String requestId;
  final RequestStatus status;
  final DateTime? expiresAt;

  factory SignupRequest.fromJson(Map<String, dynamic> j) => SignupRequest(
        requestId: asString(j['request_id']),
        status: parseRequestStatus(j['status']),
        expiresAt: asDate(j['expires_at']),
      );
}
