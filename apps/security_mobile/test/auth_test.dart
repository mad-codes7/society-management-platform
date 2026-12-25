import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:security_mobile/core/auth_api.dart';
import 'package:security_mobile/core/models.dart';

final _origin = Uri.https('guard.example.invalid');
const _societyA = '04100000-0000-4000-8000-000000000001';
const _societyB = '04100000-0000-4000-8000-000000000002';
const _userId = '30000000-0000-4000-8000-000000000001';
const _gateId = '10100000-0000-4000-8000-000000000001';
const _assignmentId = '50100000-0000-4000-8000-000000000001';
const _deviceId = '60100000-0000-4000-8000-000000000001';

http.Response _tokenResponse(String tag) => http.Response(
  jsonEncode({
    'access_token': 'access-$tag',
    'refresh_token': tag[0] * 43,
    'token_type': 'bearer',
    'expires_in': 900,
    'refresh_expires_at': '2030-01-01T00:00:00Z',
  }),
  200,
);

http.Response _meResponse(
  List<String> activeSocieties, {
  bool isSuperAdmin = false,
  bool isActive = true,
}) => http.Response(
  jsonEncode({
    'user_id': _userId,
    'email': 'demo.amber.guard@example.com',
    'is_active': isActive,
    'is_super_admin': isSuperAdmin,
    'memberships': [
      for (var i = 0; i < activeSocieties.length; i++)
        {
          'membership_id': '20000000-0000-4000-8000-00000000000${i + 1}',
          'society_id': activeSocieties[i],
          'status': 'ACTIVE',
        },
    ],
  }),
  200,
);

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test('rejects insecure HTTP and malformed API origins', () {
    for (final url in [
      'http://guard.example.invalid',
      'https://user@guard.example.invalid',
      'https://guard.example.invalid/custom',
      'https://guard.example.invalid?x=1',
    ]) {
      expect(
        () => GuardAuthApi(
          Uri.parse(url),
          MockClient((_) async => fail('unexpected call')),
        ),
        throwsArgumentError,
      );
    }
  });

  for (final status in [401, 403, 422, 429, 500, 307]) {
    test('login $status hides backend body and disables redirects', () async {
      final api = GuardAuthApi(
        _origin,
        MockClient((req) async {
          expect(req.followRedirects, isFalse);
          return http.Response('sensitive backend trace', status);
        }),
      );

      await expectLater(
        api.login('demo.amber.guard@example.com', 'sample-password'),
        throwsA(
          isA<GuardAuthFailure>().having(
            (e) => e.message,
            'message',
            isNot(contains('sensitive')),
          ),
        ),
      );
    });
  }

  test('serializes concurrent restore calls with single token rotation', () async {
    var refreshCalls = 0;
    final api = GuardAuthApi(
      _origin,
      MockClient((req) async {
        switch (req.url.path) {
          case '/api/v1/auth/refresh':
            refreshCalls++;
            expect(jsonDecode(req.body)['refresh_token'], 'a' * 43);
            return _tokenResponse('b');
          case '/api/v1/auth/me':
            expect(req.headers['Authorization'], 'Bearer access-b');
            return _meResponse([_societyA]);
          case '/api/v1/auth/logout':
            expect(jsonDecode(req.body)['refresh_token'], 'b' * 43);
            return http.Response('', 204);
          default:
            fail('unexpected path ${req.url.path}');
        }
      }),
    );

    await api.storage.write(key: api.storageKey, value: 'a' * 43);
    await Future.wait([api.restore(), api.restore()]);

    expect(refreshCalls, 1);
    expect(await api.storage.read(key: api.storageKey), 'b' * 43);

    await api.logout();
    expect(await api.restore(), isNull);
  });

  test('consumes local refresh token before send on network loss', () async {
    var attempts = 0;
    final api = GuardAuthApi(
      _origin,
      MockClient((_) async {
        attempts++;
        throw http.ClientException('offline');
      }),
    );

    await api.storage.write(key: api.storageKey, value: 'a' * 43);
    await expectLater(
      api.restore(),
      throwsA(
        isA<GuardAuthFailure>().having((e) => e.isNetworkError, 'offline', true),
      ),
    );
    expect(api.networkOffline, isTrue);
    expect(await api.restore(), isNull);
    expect(attempts, 1);
  });

  test('rejects super admin and revoked society membership', () async {
    var call = 0;
    final api = GuardAuthApi(
      _origin,
      MockClient((req) async {
        if (req.url.path.endsWith('/login')) return _tokenResponse('a');
        if (req.url.path.endsWith('/logout')) return http.Response('', 204);
        return call++ == 0
            ? _meResponse([_societyA])
            : _meResponse([_societyB]);
      }),
    );

    final session = await api.login('demo.dual@example.com', 'sample-password');
    expect(session.memberships.single.societyId, _societyA);

    await expectLater(
      api.verifySocietySelection(
        const GuardMembership(
          id: '20000000-0000-4000-8000-000000000001',
          societyId: _societyA,
        ),
      ),
      throwsA(isA<GuardAuthFailure>().having((e) => e.status, 'status', 403)),
    );

    final superAdminApi = GuardAuthApi(
      _origin,
      MockClient((req) async {
        if (req.url.path.endsWith('/login')) return _tokenResponse('s');
        if (req.url.path.endsWith('/logout')) return http.Response('', 204);
        return _meResponse([], isSuperAdmin: true);
      }),
    );
    await expectLater(
      superAdminApi.login('demo.superadmin@example.com', 'sample-password'),
      throwsA(isA<GuardAuthFailure>().having((e) => e.status, 'status', 403)),
    );
  });

  test('PR #20: fetches assigned gates, pairs device in secure storage, and authorizes', () async {
    var authzStatus = 200;
    final api = GuardAuthApi(
      _origin,
      MockClient((req) async {
        switch (req.url.path) {
          case '/api/v1/auth/login':
            return _tokenResponse('a');
          case '/api/v1/auth/me':
            return _meResponse([_societyA]);
          case '/api/v1/societies/$_societyA/guard-assignments/me':
            return http.Response(
              jsonEncode([
                {
                  'assignment_id': _assignmentId,
                  'society_id': _societyA,
                  'gate_id': _gateId,
                  'membership_id': '20000000-0000-4000-8000-000000000001',
                  'starts_at': '2026-12-25T00:00:00Z',
                  'ends_at': null,
                  'revoked_at': null,
                  'status': 'ACTIVE',
                  'gate_name': 'Amber Main Gate',
                },
              ]),
              200,
            );
          case '/api/v1/societies/$_societyA/gates/$_gateId/devices/enroll':
            expect(req.headers['X-Guard-Device-Key'], 'pair-secret-123');
            return http.Response(
              jsonEncode({
                'device_id': _deviceId,
                'device_key': 'active-device-key-999',
                'expires_at': '2030-03-25T00:00:00Z',
              }),
              200,
            );
          case '/api/v1/societies/$_societyA/gates/$_gateId/authorize':
            expect(req.headers['X-Guard-Device-Key'], 'active-device-key-999');
            if (authzStatus == 403) {
              return http.Response('{"detail":"Device revoked"}', 403);
            }
            return http.Response(
              jsonEncode({
                'user_id': _userId,
                'society_id': _societyA,
                'gate_id': _gateId,
                'assignment_id': _assignmentId,
                'device_id': _deviceId,
                'offline_admission_enabled': false,
              }),
              200,
            );
          default:
            fail('unexpected ${req.url.path}');
        }
      }),
    );

    await api.login('demo.amber.guard@example.com', 'sample-password');
    final gates = await api.fetchMyGateAssignments(_societyA);
    expect(gates.single.name, 'Amber Main Gate');
    expect(gates.single.isPreviewMock, isFalse);

    final enrolled = await api.enrollDevice(
      userId: _userId,
      societyId: _societyA,
      gateId: _gateId,
      pairingKey: 'pair-secret-123',
    );
    expect(enrolled.deviceId, _deviceId);

    final authz = await api.authorizeGate(
      userId: _userId,
      societyId: _societyA,
      gateId: _gateId,
    );
    expect(authz.assignmentId, _assignmentId);
    expect(authz.offlineAdmissionEnabled, isFalse);

    // Revocation (403) clears cached device key from secure storage.
    authzStatus = 403;
    await expectLater(
      api.authorizeGate(
        userId: _userId,
        societyId: _societyA,
        gateId: _gateId,
      ),
      throwsA(isA<GuardAuthFailure>().having((e) => e.status, 'status', 403)),
    );
    expect(
      await api.enrolledDeviceFor(
        userId: _userId,
        societyId: _societyA,
        gateId: _gateId,
      ),
      isNull,
    );
  });

  test('guard restriction check surfaces 403 for society admin route', () async {
    final api = GuardAuthApi(
      _origin,
      MockClient((req) async {
        if (req.url.path.endsWith('/login')) return _tokenResponse('a');
        if (req.url.path.endsWith('/me')) return _meResponse([_societyA]);
        if (req.url.path == '/api/v1/societies/$_societyA') {
          return http.Response('{"detail":"Insufficient permissions."}', 403);
        }
        fail('unexpected ${req.url.path}');
      }),
    );

    await api.login('demo.amber.guard@example.com', 'sample-password');
    await expectLater(
      api.verifyGuardRestriction(_societyA),
      throwsA(isA<GuardAuthFailure>().having((e) => e.status, 'status', 403)),
    );
  });
}
