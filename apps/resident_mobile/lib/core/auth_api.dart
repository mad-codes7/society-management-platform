import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

class AuthFailure implements Exception {
  final String message;
  const AuthFailure(this.message);
}

class Membership {
  final String id, society;
  const Membership(this.id, this.society);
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
    if (origin.scheme != 'https' ||
        origin.host.isEmpty ||
        origin.userInfo.isNotEmpty ||
        origin.hasQuery ||
        origin.hasFragment ||
        !['', '/'].contains(origin.path)) {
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
      origin.resolve('/api/v1/auth/$action'),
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
      if (action == 'logout' && res.statusCode == 204) return null;
      if (res.statusCode != 200 || action == 'logout') {
        throw AuthFailure(switch (res.statusCode) {
          401 =>
            action == 'login'
                ? 'Check your email and password.'
                : 'Session expired. Sign in again.',
          403 => 'Access denied. Contact your society administrator.',
          422 => 'Check the sign-in details.',
          429 => 'Too many attempts. Try again later.',
          _ => 'Service unavailable. Try again later.',
        });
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

  Future<List<Membership>> login(String email, String password) async {
    final tokens = await _send(
      'login',
      body: {'email': email.trim(), 'password': password},
    );
    if (tokens
        case {
          'access_token': String access,
          'refresh_token': String refresh,
          'token_type': 'bearer',
          'expires_in': int seconds,
          'refresh_expires_at': String expiry,
        }
        when access.isNotEmpty &&
            refresh.length == 43 &&
            seconds > 0 &&
            DateTime.tryParse(expiry) != null) {
      try {
        final profile = await _send('me', access: access);
        if (profile case {'is_active': true, 'memberships': List entries}) {
          final active = <Membership>[];
          for (final row in entries) {
            if (row case {
              'membership_id': String id,
              'society_id': String society,
              'status': 'ACTIVE',
            } when id.isNotEmpty && society.isNotEmpty) {
              active.add(Membership(id, society));
            }
          }
          await storage.write(key: key, value: refresh);
          return active;
        }
        throw const AuthFailure('Access denied. Account unavailable.');
      } catch (_) {
        try {
          await _send('logout', body: {'refresh_token': refresh});
        } on AuthFailure {
          /* Best effort after failed sign-in. */
        }
        rethrow;
      }
    }
    throw const AuthFailure('Unexpected sign-in response.');
  }

  Future<void> logout() async {
    final refresh = await storage.read(key: key);
    await storage.delete(key: key);
    if (refresh != null) {
      await _send('logout', body: {'refresh_token': refresh});
    }
  }
}
