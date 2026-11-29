enum ApiErrorKind { network, unauthorized, forbidden, notFound, conflict, rateLimited, server, other }

/// Every failure the UI needs to react to; never carries raw server text to the user.
class ApiException implements Exception {
  const ApiException(this.kind, {this.statusCode, this.detail});

  final ApiErrorKind kind;
  final int? statusCode;
  final String? detail;

  bool get isNetwork => kind == ApiErrorKind.network;
  bool get isUnauthorized => kind == ApiErrorKind.unauthorized;

  static ApiErrorKind kindForStatus(int code) {
    if (code == 401) return ApiErrorKind.unauthorized;
    if (code == 403) return ApiErrorKind.forbidden;
    if (code == 404) return ApiErrorKind.notFound;
    if (code == 409 || code == 422 || code == 400) return ApiErrorKind.conflict;
    if (code == 429) return ApiErrorKind.rateLimited;
    if (code >= 500) return ApiErrorKind.server;
    return ApiErrorKind.other;
  }

  @override
  String toString() => 'ApiException($kind, $statusCode, $detail)';
}
