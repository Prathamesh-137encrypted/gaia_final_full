import 'package:flutter/foundation.dart';

import '../models/admin.dart';
import '../services/api_exceptions.dart';
import '../services/gaia_api.dart';

/// Opens an external URL (the Android SMS app); injected so tests don't need a platform.
typedef UrlOpener = Future<bool> Function(Uri uri);

enum AdminTab { requests, users, rovers }

/// Admin panel state. The admin token lives only inside the API client's memory.
class AdminController extends ChangeNotifier {
  AdminController({required this.api, required this.openUrl});

  final GaiaApi api;
  final UrlOpener openUrl;

  bool loggedIn = false;
  bool busy = false;
  AdminTab tab = AdminTab.requests;

  /// 'invalid' | 'locked' | 'network' | 'generic'
  String? loginError;
  String? error;

  AdminOverview overview = const AdminOverview();
  List<AdminRequest> requests = [];
  List<AdminUser> users = [];
  List<AdminDevice> devices = [];

  /// Request ids whose OTP was handed to the SMS app (drives the resend / done state).
  final Set<String> otpOpened = {};

  /// Set when the SMS app could not be opened for a request id.
  String? smsFailedFor;

  Future<bool> login(String username, String password) async {
    busy = true;
    loginError = null;
    notifyListeners();
    try {
      await api.adminLogin(username: username.trim(), password: password);
      loggedIn = true;
      busy = false;
      notifyListeners();
      await refreshAll();
      return true;
    } on ApiException catch (e) {
      busy = false;
      loginError = switch (e.kind) {
        ApiErrorKind.network => 'network',
        ApiErrorKind.rateLimited => 'locked',
        ApiErrorKind.unauthorized || ApiErrorKind.forbidden || ApiErrorKind.conflict => 'invalid',
        _ => 'generic',
      };
      notifyListeners();
      return false;
    }
  }

  void logout() {
    api.adminLogout();
    loggedIn = false;
    requests = [];
    users = [];
    devices = [];
    otpOpened.clear();
    notifyListeners();
  }

  void setTab(AdminTab t) {
    tab = t;
    notifyListeners();
  }

  Future<void> refreshAll() async {
    try {
      final results = await Future.wait([
        api.adminOverview(),
        api.adminRequests('all'),
        api.adminUsers(),
        api.adminDevices(),
      ]);
      overview = results[0] as AdminOverview;
      requests = (results[1] as List<AdminRequest>)
          .where((r) => r.status.name == 'pending' || r.status.name == 'sent')
          .toList();
      users = results[2] as List<AdminUser>;
      devices = results[3] as List<AdminDevice>;
      error = null;
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
      if (e.isUnauthorized) logout();
    }
    notifyListeners();
  }

  /// Generates a fresh OTP and opens the SMS app prefilled; the admin only has to tap send.
  Future<bool> sendOtp(AdminRequest request) async {
    smsFailedFor = null;
    try {
      final issue = await api.adminSendOtp(request.id);
      final opened = await openUrl(buildSmsUri(issue.phone, issue.message));
      if (opened) {
        otpOpened.add(request.id);
      } else {
        smsFailedFor = request.id;
      }
      await refreshAll();
      return opened;
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
      notifyListeners();
      return false;
    }
  }

  Future<void> reject(AdminRequest request) async {
    try {
      await api.adminReject(request.id);
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
    }
    await refreshAll();
  }

  Future<void> disable(AdminUser user) async {
    try {
      await api.adminDisableUser(user.id);
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
    }
    await refreshAll();
  }

  Future<NewDevice?> registerRover({required String userId, required String name}) async {
    try {
      final d = await api.adminCreateDevice(userId: userId, name: name);
      await refreshAll();
      return d;
    } on ApiException catch (e) {
      error = e.isNetwork ? 'network' : 'generic';
      notifyListeners();
      return null;
    }
  }
}
