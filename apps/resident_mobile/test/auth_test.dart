import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:resident_mobile/core/auth_api.dart';
import 'package:resident_mobile/main.dart';

final origin = Uri.https('resident.example.invalid');
void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  test('reject insecure and embedded credentials', () {
    for (final url in [
      'http://example.invalid',
      'https://name@example.invalid',
      'https://example.invalid/path',
    ]) {
      expect(
        () => AuthApi(
          Uri.parse(url),
          MockClient((_) async => fail('unexpected')),
        ),
        throwsArgumentError,
      );
    }
  });
  for (final status in [401, 403, 422, 429, 500, 307]) {
    test('login $status stays private and never redirects', () async {
      final api = AuthApi(
        origin,
        MockClient((req) async {
          expect(req.followRedirects, false);
          return http.Response('private detail', status);
        }),
      );
      await expectLater(
        api.login('a@example.invalid', 'test'),
        throwsA(
          isA<AuthFailure>().having(
            (e) => e.message,
            'safe',
            isNot(contains('private')),
          ),
        ),
      );
    });
  }
  testWidgets('preview disables credentials and routes back', (t) async {
    await t.pumpWidget(const ResidentApp());
    expect(t.widget<TextField>(find.byType(TextField).first).enabled, false);
    await t.tap(find.text('Explore preview'));
    await t.pumpAndSettle();
    expect(find.textContaining('No connected society'), findsOneWidget);
    await t.pageBack();
    await t.pumpAndSettle();
    expect(find.text('Welcome home'), findsOneWidget);
  });
  testWidgets('invalid input, network loss and duplicate tap', (t) async {
    var calls = 0;
    final api = AuthApi(
      origin,
      MockClient((_) async {
        calls++;
        throw http.ClientException('private');
      }),
    );
    await t.pumpWidget(ResidentApp(api: api));
    await t.pumpAndSettle();
    await t.tap(find.text('Sign in'));
    await t.pump();
    expect(calls, 0);
    await t.enterText(find.byType(TextField).first, 'a@example.invalid');
    await t.enterText(find.byType(TextField).last, 'sample');
    await t.tap(find.text('Sign in'));
    await t.tap(find.text('Sign in'));
    await t.pumpAndSettle();
    expect(calls, 1);
    expect(find.textContaining('Connection failed'), findsOneWidget);
  });
  for (final hasActive in [true, false]) {
    testWidgets('membership filtering and logout, active=$hasActive', (
      t,
    ) async {
      const activeId = '10000000-0000-4000-8000-000000000001';
      const disabledId = '10000000-0000-4000-8000-000000000002';
      final refresh = 'x' * 43;
      final api = AuthApi(
        origin,
        MockClient((req) async {
          switch (req.url.path) {
            case '/api/v1/auth/login':
              return http.Response(
                jsonEncode({
                  'access_token': 'fixture',
                  'refresh_token': refresh,
                  'expires_in': 900,
                  'refresh_expires_at': '2030-01-01T00:00:00Z',
                  'token_type': 'bearer',
                }),
                200,
              );
            case '/api/v1/auth/me':
              expect(req.headers['Authorization'], 'Bearer fixture');
              return http.Response(
                jsonEncode({
                  'is_active': true,
                  'is_super_admin': false,
                  'user_id': '30000000-0000-4000-8000-000000000001',
                  'person_id': null,
                  'email': 'a@example.org',
                  'memberships': [
                    for (final s in [if (hasActive) 'ACTIVE', 'INACTIVE'])
                      {
                        'membership_id': s == 'ACTIVE'
                            ? '20000000-0000-4000-8000-000000000001'
                            : '20000000-0000-4000-8000-000000000002',
                        'society_id': s == 'ACTIVE' ? activeId : disabledId,
                        'status': s,
                        'society_name': s == 'ACTIVE'
                            ? 'Amber Court'
                            : 'Hidden Court',
                        'roles': ['tenant'],
                        'permissions': [
                          'notification:read',
                          'property:read',
                          'resident:read',
                        ],
                      },
                  ],
                }),
                200,
              );
            case '/api/v1/auth/logout':
              expect(jsonDecode(req.body), {'refresh_token': refresh});
              return http.Response('', 204);
            default:
              fail('unknown request');
          }
        }),
      );
      await t.pumpWidget(ResidentApp(api: api));
      await t.pumpAndSettle();
      await t.enterText(find.byType(TextField).first, 'a@example.invalid');
      await t.enterText(find.byType(TextField).last, 'test');
      await t.tap(find.text('Sign in'));
      await t.pumpAndSettle();
      expect(
        find.text('Amber Court'),
        hasActive ? findsOneWidget : findsNothing,
      );
      expect(find.text('Hidden Court'), findsNothing);
      if (!hasActive) {
        expect(find.textContaining('No active society'), findsOneWidget);
      }
      expect(find.text(disabledId), findsNothing);
      expect(await api.storage.read(key: api.key), refresh);
      await t.tap(find.text('Sign out'));
      await t.pumpAndSettle();
      expect(await api.storage.read(key: api.key), isNull);
      expect(find.text(activeId), findsNothing);
    });
  }
}
