/// Phone numbers go to the backend as E.164. A bare 10-digit number is treated as Indian (+91).
String normalizePhone(String input) {
  final cleaned = input.replaceAll(RegExp(r'[\s\-()]'), '');
  if (cleaned.startsWith('+')) return cleaned;
  if (cleaned.startsWith('00')) return '+${cleaned.substring(2)}';
  if (cleaned.length == 10) return '+91$cleaned';
  if (cleaned.length == 12 && cleaned.startsWith('91')) return '+$cleaned';
  return cleaned;
}

bool isValidPhone(String input) => RegExp(r'^\+\d{10,15}$').hasMatch(normalizePhone(input));

/// True when the sign-in field looks like a phone number rather than a username.
/// Usernames always start with a letter, so digits/+ at the start are unambiguous.
bool looksLikePhone(String input) => RegExp(r'^[+\d][\d\s\-()+]*$').hasMatch(input.trim());

final _usernameRule = RegExp(r'^[A-Za-z][A-Za-z0-9_]{2,23}$');

bool isValidUsername(String input) => _usernameRule.hasMatch(input);

bool isValidPassword(String input) => input.length >= 8;
