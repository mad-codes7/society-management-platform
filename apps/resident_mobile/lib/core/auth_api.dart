import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

part 'household.dart';

class AuthFailure implements Exception {
  final String message;
  final int? status;
  const AuthFailure(this.message, [this.status]);
}

class Membership {
  final String id, society;
  final String? societyName;
  const Membership(this.id, this.society, {this.societyName});
}

class AuthApi {
  final Uri origin;
  final http.Client client;
  final FlutterSecureStorage storage;
  String get key => 'resident.refresh.v1.${origin.origin}';
  AuthApi(
    this.origin,
    this.client, {
    this.storage = const FlutterSecureStorage(),
  }) {
    final local =
        kDebugMode &&
        origin.scheme == 'http' &&
        origin.port == 8000 &&
        const ['localhost', '127.0.0.1', '10.0.2.2'].contains(origin.host);
    if ((!local && origin.scheme != 'https') ||
        origin.host.isEmpty ||
        origin.userInfo.isNotEmpty ||
        origin.hasQuery ||
        origin.hasFragment ||
        !['', '/', '/api/v1', '/api/v1/'].contains(origin.path)) {
      throw ArgumentError('Set an HTTPS API origin.');
    }
  }

  Future<dynamic> _send(
    String action, {
    Map<String, String>? body,
    String? access,
  }) async {
    final req = http.Request(
      body == null ? 'GET' : 'POST',
      origin.resolve('/api/v1/$action'),
    )..followRedirects = false;
    if (body != null) {
      req.headers['Content-Type'] = 'application/json';
      req.body = jsonEncode(body);
    }
    if (access != null) req.headers['Authorization'] = 'Bearer $access';
    try {
      final res = await client
          .send(req)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 15));
      if (action == 'auth/logout' && res.statusCode == 204) return null;
      if (res.statusCode != 200 || action == 'auth/logout') {
        throw AuthFailure(switch (res.statusCode) {
          401 =>
            action == 'auth/login'
                ? 'Check your email and password.'
                : 'Session expired. Sign in again.',
          403 => 'Access denied. Contact your society administrator.',
          422 => 'Check the sign-in details.',
          429 => 'Too many attempts. Try again later.',
          _ => 'Service unavailable. Try again later.',
        }, res.statusCode);
      }
      return jsonDecode(utf8.decode(res.bodyBytes));
    } on FormatException {
      throw const AuthFailure('Unexpected server response.');
    } on TimeoutException {
      throw const AuthFailure('Request timed out. Try again.');
    } on IOException {
      throw const AuthFailure('Connection failed. Check your network.');
    } on http.ClientException {
      throw const AuthFailure('Connection failed. Check your network.');
    }
  }

  // Serialize all session transitions, including restore, refresh and logout.
  Future<void> _tail = Future.value();
  Future<T> _serial<T>(Future<T> Function() task) {
    final next = _tail.then((_) => task());
    _tail = next.then<void>((_) {}, onError: (Object _) {});
    return next;
  }

  String? _access;
  DateTime? _expires;
  bool get signedIn => _access != null;
  Duration get remaining =>
      _expires?.difference(DateTime.now()) ?? Duration.zero;
  static const expired = AuthFailure('Session expired. Sign in again.', 401);

  Future<void> _accept(dynamic tokens) async {
    if (tokens case {
      'access_token': String access,
      'refresh_token': String refresh,
      'token_type': 'bearer',
      'expires_in': int seconds,
      'refresh_expires_at': String expiry,
    } when access.isNotEmpty && refresh.length == 43 && seconds > 0) {
      final deadline = DateTime.tryParse(expiry);
      final now = DateTime.now();
      if (deadline == null || !deadline.isAfter(now)) throw expired;
      await storage.write(key: key, value: refresh);
      _access = access;
      final end = now.add(Duration(seconds: seconds));
      _expires = end.isBefore(deadline) ? end : deadline;
      return;
    }
    throw const AuthFailure('Unexpected sign-in response.');
  }

  Future<void> _rotate() async {
    _access = null;
    _expires = null;
    final refresh = await storage.read(key: key);
    if (refresh == null) throw expired;
    // Consume locally before sending. A timeout must never replay the old credential.
    await storage.delete(key: key);
    try {
      await _accept(
        await _send('auth/refresh', body: {'refresh_token': refresh}),
      );
    } on AuthFailure catch (e) {
      if (e.status == 401) throw expired;
      throw const AuthFailure('Could not renew your session. Sign in again.');
    }
  }

  Future<dynamic> _read(String path) async {
    if (!signedIn) throw expired;
    final due = remaining <= Duration.zero;
    if (due) await _rotate();
    for (var attempt = 0; attempt < 2; attempt++) {
      try {
        return await _send(path, access: _access);
      } on AuthFailure catch (e) {
        if (e.status != 401) rethrow;
        if (due || attempt == 1) {
          _access = null;
          await storage.delete(key: key);
          throw expired;
        }
        await _rotate();
      }
    }
    throw expired;
  }

  Future<_Profile> _profile() async {
    final profile = await _read('auth/me');
    if (profile case {
      'is_active': true,
      'is_super_admin': false,
      'person_id': String? person,
      'memberships': List entries,
    }) {
      final active = <Membership>[];
      for (final row in entries) {
        if (row case {
          'membership_id': String id,
          'society_id': String society,
          'status': 'ACTIVE',
        } when _uuid.hasMatch(id) && _uuid.hasMatch(society)) {
          final name = row['society_name'];
          active.add(
            Membership(
              id,
              society,
              societyName: name is String && name.trim().isNotEmpty
                  ? name.trim()
                  : null,
            ),
          );
        }
      }
      return (person: person, memberships: active);
    }
    throw const AuthFailure(
      'Access denied. Use an active resident account.',
      403,
    );
  }

  Future<List<Membership>> login(String email, String password) =>
      _serial(() async {
        if (signedIn) {
          throw const AuthFailure('Sign out before changing accounts.');
        }
        await _accept(
          await _send(
            'auth/login',
            body: {'email': email.trim(), 'password': password},
          ),
        );
        try {
          return (await _profile()).memberships;
        } catch (_) {
          try {
            await _logout();
          } on AuthFailure {
            /* Preserve the profile failure. */
          }
          rethrow;
        }
      });

  Future<List<Membership>?> restore() => _serial(() async {
    if (!signedIn) {
      if (await storage.read(key: key) == null) return null;
      await _rotate();
    }
    return (await _profile()).memberships;
  });

  String societyLabel(Membership row) => row.societyName ?? row.society;

  Future<SocietyHome> select(Membership choice) => _serial(() async {
    final profile = await _profile();
    final matches = profile.memberships.where(
      (m) => m.id == choice.id && m.society == choice.society,
    );
    if (matches.length != 1) {
      throw const AuthFailure(
        'Membership unavailable. Refresh your societies.',
        403,
      );
    }
    final selected = matches.single;
    final records = <OwnResidence>[];
    final person = profile.person;
    if (person == null || !_uuid.hasMatch(person)) {
      return SocietyHome._(selected, records);
    }
    final rows = await _read('residents/societies/${selected.society}');
    if (rows is! List) throw const AuthFailure('Unexpected resident response.');
    // Some accounts can read a directory. Never expose other households here.
    for (final row in rows) {
      if (row
          case {
            'society_id': String society,
            'person_id': String owner,
            'status': 'ACTIVE',
            'unit_id': String unit,
            'resident_type': String type,
            'resident_id': String resident,
            'is_primary': bool primary,
            'person': {'person_id': String linked, 'full_name': String name},
          }
          when society == selected.society &&
              owner == person &&
              linked == person &&
              _uuid.hasMatch(unit) &&
              _uuid.hasMatch(resident)) {
        records.add((
          id: resident,
          name: name,
          unit: unit,
          type: type,
          primary: primary,
          email: row['person']['email'] as String?,
          mobile: row['person']['mobile'] as String?,
        ));
      }
    }
    return _household(selected, records, person);
  });

  Future<void> logout() => _serial(_logout);
  Future<void> _logout() async {
    _access = null;
    _expires = null;
    final refresh = await storage.read(key: key);
    await storage.delete(key: key);
    if (refresh != null) {
      await _send('auth/logout', body: {'refresh_token': refresh});
    }
  }
}

final _uuid = RegExp(r'^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$');
typedef _Profile = ({String? person, List<Membership> memberships});
