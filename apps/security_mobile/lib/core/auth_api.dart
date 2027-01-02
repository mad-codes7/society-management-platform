import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import 'models.dart';

class GuardAuthFailure implements Exception {
  const GuardAuthFailure(
    this.message, {
    this.status,
    this.isNetworkError = false,
  });

  final String message;
  final int? status;
  final bool isNetworkError;
}

class GuardAuthApi {
  GuardAuthApi(
    this.origin,
    this.client, {
    this.storage = const FlutterSecureStorage(),
  }) {
    final isLocalDebug =
        kDebugMode &&
        origin.scheme == 'http' &&
        origin.port == 8000 &&
        const ['localhost', '127.0.0.1', '10.0.2.2'].contains(origin.host);
    if ((!isLocalDebug && origin.scheme != 'https') ||
        origin.host.isEmpty ||
        origin.userInfo.isNotEmpty ||
        origin.hasQuery ||
        origin.hasFragment ||
        !['', '/', '/api/v1', '/api/v1/'].contains(origin.path)) {
      throw ArgumentError('Set an HTTPS API origin.');
    }
  }

  final Uri origin;
  final http.Client client;
  final FlutterSecureStorage storage;

  String get storageKey => 'security.refresh.v1.${origin.origin}';

  String _deviceStorageKey(String userId, String societyId, String gateId) =>
      'security.device.v1.${origin.origin}.$userId.$societyId.$gateId';

  Future<void> _tail = Future.value();

  Future<T> _serial<T>(Future<T> Function() task) {
    final next = _tail.then((_) => task());
    _tail = next.then<void>((_) {}, onError: (Object _) {});
    return next;
  }

  String? _accessToken;
  DateTime? _expiresAt;
  bool _networkOffline = false;

  bool get signedIn => _accessToken != null;
  bool get networkOffline => _networkOffline;
  Duration get remaining =>
      _expiresAt?.difference(DateTime.now()) ?? Duration.zero;
  bool get accessExpired => remaining <= Duration.zero;

  static const sessionExpiredFailure = GuardAuthFailure(
    'Session expired. Sign in again.',
    status: 401,
  );

  Future<dynamic> _send(
    String action, {
    String? method,
    Map<String, String>? body,
    Map<String, String>? headers,
    String? accessToken,
  }) async {
    final resolvedMethod = method ?? (body == null ? 'GET' : 'POST');
    final req = http.Request(resolvedMethod, origin.resolve('/api/v1/$action'))
      ..followRedirects = false;

    if (headers != null) {
      req.headers.addAll(headers);
    }
    if (body != null) {
      req.headers['Content-Type'] = 'application/json';
      req.body = jsonEncode(body);
    }
    if (accessToken != null) {
      req.headers['Authorization'] = 'Bearer $accessToken';
    }

    try {
      final res = await client
          .send(req)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 15));
      _networkOffline = false;

      if (action == 'auth/logout' && res.statusCode == 204) {
        return null;
      }
      if (res.statusCode != 200 || action == 'auth/logout') {
        throw GuardAuthFailure(switch (res.statusCode) {
          401 =>
            action == 'auth/login'
                ? 'Check your email and password.'
                : 'Session expired. Sign in again.',
          403 =>
            'Access denied. Guard permissions or device key are not valid.',
          404 => 'Requested society or gate resource is unavailable.',
          409 => 'Operation conflicts with current gate or device state.',
          422 => 'Check the submitted details.',
          429 => 'Too many attempts. Try again shortly.',
          _ => 'Service unavailable. Try again later.',
        }, status: res.statusCode);
      }
      return jsonDecode(utf8.decode(res.bodyBytes));
    } on FormatException {
      throw const GuardAuthFailure('Unexpected server response.');
    } on TimeoutException {
      _networkOffline = true;
      throw const GuardAuthFailure(
        'Request timed out. Offline admission is disabled.',
        isNetworkError: true,
      );
    } on IOException {
      _networkOffline = true;
      throw const GuardAuthFailure(
        'Network unavailable. Offline admission is disabled.',
        isNetworkError: true,
      );
    } on http.ClientException {
      _networkOffline = true;
      throw const GuardAuthFailure(
        'Connection failed. Offline admission is disabled.',
        isNetworkError: true,
      );
    }
  }

  Future<void> _acceptTokens(dynamic tokens) async {
    if (tokens case {
      'access_token': String access,
      'refresh_token': String refresh,
      'token_type': 'bearer',
      'expires_in': int seconds,
      'refresh_expires_at': String expiry,
    } when access.isNotEmpty && refresh.length == 43 && seconds > 0) {
      final refreshDeadline = DateTime.tryParse(expiry);
      final now = DateTime.now();
      if (refreshDeadline == null || !refreshDeadline.isAfter(now)) {
        throw sessionExpiredFailure;
      }
      await storage.write(key: storageKey, value: refresh);
      _accessToken = access;
      final accessDeadline = now.add(Duration(seconds: seconds));
      _expiresAt = accessDeadline.isBefore(refreshDeadline)
          ? accessDeadline
          : refreshDeadline;
      return;
    }
    throw const GuardAuthFailure('Unexpected sign-in response.');
  }

  Future<void> _rotate() async {
    _accessToken = null;
    _expiresAt = null;
    final refresh = await storage.read(key: storageKey);
    if (refresh == null) {
      throw sessionExpiredFailure;
    }
    // Consume locally before sending so a timeout never replays a spent token.
    await storage.delete(key: storageKey);
    try {
      await _acceptTokens(
        await _send('auth/refresh', body: {'refresh_token': refresh}),
      );
    } on GuardAuthFailure catch (error) {
      if (error.status == 401) {
        throw sessionExpiredFailure;
      }
      throw GuardAuthFailure(
        error.isNetworkError
            ? error.message
            : 'Could not renew your session. Sign in again.',
        status: error.status,
        isNetworkError: error.isNetworkError,
      );
    }
  }

  Future<dynamic> _requestAuthenticated(
    String path, {
    String method = 'GET',
    Map<String, String>? body,
    Map<String, String>? headers,
  }) async {
    if (!signedIn) {
      throw sessionExpiredFailure;
    }
    final due = accessExpired;
    if (due) {
      await _rotate();
    }
    for (var attempt = 0; attempt < 2; attempt++) {
      try {
        return await _send(
          path,
          method: method,
          body: body,
          headers: headers,
          accessToken: _accessToken,
        );
      } on GuardAuthFailure catch (error) {
        if (error.status != 401) {
          rethrow;
        }
        if (due || attempt == 1) {
          _accessToken = null;
          _expiresAt = null;
          await storage.delete(key: storageKey);
          throw sessionExpiredFailure;
        }
        await _rotate();
      }
    }
    throw sessionExpiredFailure;
  }

  Future<GuardSessionInfo> _fetchGuardProfile() async {
    final profile = await _requestAuthenticated('auth/me');
    if (profile case {
      'is_active': true,
      'is_super_admin': false,
      'user_id': String userId,
      'memberships': List entries,
    } when _uuid.hasMatch(userId)) {
      final active = <GuardMembership>[];
      for (final row in entries) {
        if (row case {
          'membership_id': String id,
          'society_id': String societyId,
          'status': 'ACTIVE',
        } when _uuid.hasMatch(id) && _uuid.hasMatch(societyId)) {
          final societyName = row['society_name'] is String
              ? row['society_name'] as String
              : null;
          final rawRoles = row['roles'];
          final rawPermissions = row['permissions'];
          final hasGrants = rawRoles is List && rawPermissions is List;
          final roles = rawRoles is List
              ? List<String>.unmodifiable(
                  rawRoles.whereType<String>().toList()..sort(),
                )
              : const <String>[];
          final permissions = rawPermissions is List
              ? List<String>.unmodifiable(
                  rawPermissions.whereType<String>().toList()..sort(),
                )
              : const <String>[];
          active.add(
            GuardMembership(
              id: id,
              societyId: societyId,
              societyName: societyName,
              roles: roles,
              permissions: permissions,
              hasGrantsContext: hasGrants,
            ),
          );
        }
      }
      return GuardSessionInfo(userId: userId, memberships: active);
    }
    throw const GuardAuthFailure(
      'Access denied. Use an active society guard account.',
      status: 403,
    );
  }

  Future<GuardSessionInfo> login(String email, String password) =>
      _serial(() async {
        if (signedIn) {
          throw const GuardAuthFailure('Sign out before changing accounts.');
        }
        await _acceptTokens(
          await _send(
            'auth/login',
            body: {'email': email.trim(), 'password': password},
          ),
        );
        try {
          return await _fetchGuardProfile();
        } catch (_) {
          try {
            await _logoutInternal();
          } on GuardAuthFailure {
            /* Preserve the profile failure. */
          }
          rethrow;
        }
      });

  Future<GuardSessionInfo?> restore() => _serial(() async {
    if (!signedIn) {
      if (await storage.read(key: storageKey) == null) {
        return null;
      }
      await _rotate();
    }
    try {
      return await _fetchGuardProfile();
    } on GuardAuthFailure catch (failure) {
      if (failure.status == 403) {
        try {
          await _logoutInternal();
        } on GuardAuthFailure {
          // Keep the original denial.
        }
      }
      rethrow;
    }
  });

  /// Re-validates active membership and confirms guard stays scoped to [choice].
  Future<GuardMembership> verifySocietySelection(GuardMembership choice) =>
      _serial(() async {
        final profile = await _fetchGuardProfile();
        final matches = profile.memberships.where(
          (m) => m.id == choice.id && m.societyId == choice.societyId,
        );
        if (matches.length != 1 || !matches.single.canOperateGate) {
          throw const GuardAuthFailure(
            'Society membership or gate permission is unavailable.',
            status: 403,
          );
        }
        return matches.single;
      });

  /// PR #20: Lists the guard's active gate assignments in [societyId].
  Future<List<GateSummary>> fetchMyGateAssignments(
    GuardMembership membership,
  ) => _serial(() async {
    final societyId = membership.societyId;
    final raw = await _requestAuthenticated(
      'societies/$societyId/guard-assignments/me',
    );
    if (raw is! List) {
      throw const GuardAuthFailure('Unexpected gate assignments response.');
    }
    final gates = <GateSummary>[];
    for (final row in raw) {
      if (row
          case {
            'assignment_id': String assignmentId,
            'society_id': String rowSocietyId,
            'gate_id': String gateId,
            'gate_name': String gateName,
            'status': 'ACTIVE',
            'membership_id': String membershipId,
          }
          when _uuid.hasMatch(assignmentId) &&
              membershipId == membership.id &&
              rowSocietyId == societyId &&
              _uuid.hasMatch(gateId)) {
        gates.add(
          GateSummary(
            gateId: gateId,
            societyId: societyId,
            name: gateName,
            code: gateId.substring(0, 8).toUpperCase(),
            assignmentId: assignmentId,
            isPreviewMock: false,
          ),
        );
      }
    }
    return gates;
  });

  Future<EnrolledDeviceInfo?> enrolledDeviceFor({
    required String userId,
    required String societyId,
    required String gateId,
  }) async {
    final raw = await storage.read(
      key: _deviceStorageKey(userId, societyId, gateId),
    );
    if (raw == null) return null;
    try {
      final decoded = jsonDecode(raw);
      if (decoded case {
        'device_id': String deviceId,
        'device_key': String deviceKey,
        'expires_at': String expiresAtRaw,
      } when _uuid.hasMatch(deviceId) && deviceKey.isNotEmpty) {
        final expiresAt = DateTime.tryParse(expiresAtRaw);
        if (expiresAt != null && expiresAt.isAfter(DateTime.now())) {
          return EnrolledDeviceInfo(deviceId: deviceId, expiresAt: expiresAt);
        }
      }
    } on FormatException {
      /* Corrupted entry falls through to cleanup. */
    }
    await storage.delete(key: _deviceStorageKey(userId, societyId, gateId));
    return null;
  }

  /// PR #20: Exchanges a 10-minute pairing key for an active 90-day device key
  /// stored only in secure storage (never in SQLite or logs).
  Future<EnrolledDeviceInfo> enrollDevice({
    required String userId,
    required String societyId,
    required String gateId,
    required String pairingKey,
  }) => _serial(() async {
    final trimmed = pairingKey.trim();
    if (trimmed.isEmpty) {
      throw const GuardAuthFailure('Enter the administrator pairing key.');
    }
    final raw = await _requestAuthenticated(
      'societies/$societyId/gates/$gateId/devices/enroll',
      method: 'POST',
      headers: {'X-Guard-Device-Key': trimmed},
    );
    if (raw case {
      'device_id': String deviceId,
      'device_key': String activeKey,
      'expires_at': String expiresAtRaw,
    } when _uuid.hasMatch(deviceId) && activeKey.isNotEmpty) {
      final expiresAt = DateTime.tryParse(expiresAtRaw);
      if (expiresAt == null || !expiresAt.isAfter(DateTime.now())) {
        throw const GuardAuthFailure(
          'Enrolled device credential already expired.',
        );
      }
      await storage.write(
        key: _deviceStorageKey(userId, societyId, gateId),
        value: jsonEncode({
          'device_id': deviceId,
          'device_key': activeKey,
          'expires_at': expiresAt.toUtc().toIso8601String(),
        }),
      );
      return EnrolledDeviceInfo(deviceId: deviceId, expiresAt: expiresAt);
    }
    throw const GuardAuthFailure('Unexpected device enrollment response.');
  });

  /// PR #20: Authorizes live guard session + active device key at [gateId].
  Future<GateAuthorization> authorizeGate({
    required String userId,
    required String societyId,
    required String gateId,
  }) => _serial(() async {
    final storageSlot = _deviceStorageKey(userId, societyId, gateId);
    final credential = await _activeDeviceCredential(storageSlot);

    try {
      final raw = await _requestAuthenticated(
        'societies/$societyId/gates/$gateId/authorize',
        method: 'POST',
        headers: {'X-Guard-Device-Key': credential.key},
      );
      if (raw
          case {
            'user_id': String authUserId,
            'society_id': String authSocietyId,
            'gate_id': String authGateId,
            'assignment_id': String assignmentId,
            'device_id': String deviceId,
            'offline_admission_enabled': false,
          }
          when authUserId == userId &&
              authSocietyId == societyId &&
              authGateId == gateId &&
              _uuid.hasMatch(assignmentId) &&
              deviceId == credential.id) {
        return GateAuthorization(
          userId: authUserId,
          societyId: authSocietyId,
          gateId: authGateId,
          assignmentId: assignmentId,
          deviceId: deviceId,
          offlineAdmissionEnabled: false,
        );
      }
      throw const GuardAuthFailure('Unexpected gate authorization response.');
    } on GuardAuthFailure catch (error) {
      // Generic 403 does not distinguish revoked keys from inactive gates or
      // expired assignments, so keep the enrolled device key until explicit reset.
      if (error.status == 403) {
        throw const GuardAuthFailure(
          'Access denied (403). Your enrolled device key was kept; check gate status, shift assignment, or re-enroll only if revoked.',
          status: 403,
        );
      }
      rethrow;
    }
  });

  Future<({String id, String key})> _activeDeviceCredential(String slot) async {
    final saved = await storage.read(key: slot);
    if (saved != null) {
      try {
        if (jsonDecode(saved)
            case {
              'device_id': String id,
              'device_key': String key,
              'expires_at': String expires,
            }
            when _uuid.hasMatch(id) &&
                key.isNotEmpty &&
                (DateTime.tryParse(expires)?.isAfter(DateTime.now()) ??
                    false)) {
          return (id: id, key: key);
        }
      } on FormatException {
        // An invalid credential cannot authorize a request.
      }
    }
    throw const GuardAuthFailure(
      'Device credential unavailable or expired. Pair this device again.',
      status: 403,
    );
  }

  /// Online status only. The JWS is discarded and never used for admission.
  Future<GateSnapshotStatus> checkSnapshotPolicy({
    required String userId,
    required String societyId,
    required String gateId,
  }) => _serial(() async {
    final credential = await _activeDeviceCredential(
      _deviceStorageKey(userId, societyId, gateId),
    );
    final raw = await _requestAuthenticated(
      'societies/$societyId/gates/$gateId/offline-snapshot',
      method: 'POST',
      headers: {'X-Guard-Device-Key': credential.key},
    );
    if (raw
        case {
          'snapshot_id': String id,
          'snapshot': String signed,
          'server_time': int anchor,
          'expires_at': int expiry,
          'policy_version': int version,
          'upload_cutoff_seconds': int cutoff,
          'offline_admission_enabled': false,
        }
        when _uuid.hasMatch(id) &&
            signed.isNotEmpty &&
            anchor > 0 &&
            expiry > anchor &&
            expiry - anchor <= 86400 &&
            version > 0 &&
            cutoff > 0) {
      return GateSnapshotStatus(
        policyVersion: version,
        expiresAt: DateTime.fromMillisecondsSinceEpoch(
          expiry * 1000,
          isUtc: true,
        ),
      );
    }
    throw const GuardAuthFailure(
      'Unexpected snapshot response. Offline admission is disabled.',
    );
  });

  Future<void> clearEnrolledDevice({
    required String userId,
    required String societyId,
    required String gateId,
  }) => _serial(
    () => storage.delete(key: _deviceStorageKey(userId, societyId, gateId)),
  );

  Future<void> logout() => _serial(_logoutInternal);

  Future<void> _logoutInternal() async {
    _accessToken = null;
    _expiresAt = null;
    final refresh = await storage.read(key: storageKey);
    await storage.delete(key: storageKey);
    if (refresh != null) {
      await _send('auth/logout', body: {'refresh_token': refresh});
    }
  }
}

final _uuid = RegExp(r'^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$');
