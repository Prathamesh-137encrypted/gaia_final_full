import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../models/account.dart';

/// Where the user's tokens live between launches. Admin tokens are never stored.
abstract class TokenStore {
  Future<AuthTokens?> read();
  Future<void> write(AuthTokens tokens);
  Future<void> clear();
}

class SecureTokenStore implements TokenStore {
  SecureTokenStore([FlutterSecureStorage? storage])
      : _storage = storage ?? const FlutterSecureStorage();
  final FlutterSecureStorage _storage;
  static const _kAccess = 'gaia_access';
  static const _kRefresh = 'gaia_refresh';

  @override
  Future<AuthTokens?> read() async {
    try {
      final a = await _storage.read(key: _kAccess);
      final r = await _storage.read(key: _kRefresh);
      if (a == null || r == null) return null;
      return AuthTokens(access: a, refresh: r);
    } catch (_) {
      return null;
    }
  }

  @override
  Future<void> write(AuthTokens tokens) async {
    try {
      await _storage.write(key: _kAccess, value: tokens.access);
      await _storage.write(key: _kRefresh, value: tokens.refresh);
    } catch (_) {
      // Storage unavailable: the session simply won't survive a restart.
    }
  }

  @override
  Future<void> clear() async {
    try {
      await _storage.delete(key: _kAccess);
      await _storage.delete(key: _kRefresh);
    } catch (_) {}
  }
}

class MemoryTokenStore implements TokenStore {
  AuthTokens? _tokens;

  @override
  Future<AuthTokens?> read() async => _tokens;

  @override
  Future<void> write(AuthTokens tokens) async => _tokens = tokens;

  @override
  Future<void> clear() async => _tokens = null;
}
