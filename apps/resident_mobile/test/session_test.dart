import 'dart:convert';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:resident_mobile/core/auth_api.dart';
import 'package:resident_mobile/main.dart';

const a = '10000000-0000-4000-8000-000000000001';
const b = '10000000-0000-4000-8000-000000000002';
const person = '20000000-0000-4000-8000-000000000001';
const unit = '30000000-0000-4000-8000-000000000001';
final origin = Uri.parse('http://localhost:8000/api/v1');
http.Response ok(Object value) => http.Response(jsonEncode(value), 200);
http.Response tokens(String marker) => ok({
  'access_token': 'access-$marker',
  'refresh_token': marker * 43,
  'token_type': 'bearer',
  'expires_in': 900,
  'refresh_expires_at': DateTime.now()
      .toUtc()
      .add(const Duration(days: 2))
      .toIso8601String(),
});
http.Response profile(List<String> societies) => ok({
  'is_active': true,
  'is_super_admin': false,
  'person_id': person,
  'memberships': [
    for (final id in societies)
      {
        'society_id': id,
        'membership_id': id.replaceFirst('1', '4'),
        'status': 'ACTIVE',
      },
  ],
});
Map<String, Object> residence(String society, String owner, String name) => {
  'society_id': society,
  'resident_id': '50000000-0000-4000-8000-000000000001',
  'person_id': owner,
  'status': 'ACTIVE',
  'unit_id': unit,
  'resident_type': 'OWNER',
  'is_primary': true,
  'person': {'person_id': owner, 'full_name': name},
};

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  test(
    'debug HTTP is restricted to the local development addresses and port',
    () {
      final client = MockClient((_) async => fail('no requests'));
      for (final host in ['localhost', '127.0.0.1', '10.0.2.2']) {
        AuthApi(Uri.parse('http://$host:8000/api/v1'), client);
      }
      for (final url in [
        'http://localhost:8080',
        'http://localhost.example.org:8000',
        'http://10.0.2.3:8000',
        'http://localhost:8000/api/v2',
      ]) {
        expect(() => AuthApi(Uri.parse(url), client), throwsArgumentError);
      }
    },
  );
  test(
    'concurrent session restores rotate once and logout revokes the replacement',
    () async {
      var rotations = 0;
      final api = AuthApi(
        origin,
        MockClient((r) async {
          switch (r.url.path) {
            case '/api/v1/auth/refresh':
              rotations++;
              expect(jsonDecode(r.body)['refresh_token'], 'a' * 43);
              return tokens('b');
            case '/api/v1/auth/me':
              expect(r.headers['Authorization'], 'Bearer access-b');
              return profile([a]);
            case '/api/v1/auth/logout':
              expect(jsonDecode(r.body)['refresh_token'], 'b' * 43);
              return http.Response('', 204);
            default:
              fail('unexpected route');
          }
        }),
      );
      await api.storage.write(key: api.key, value: 'a' * 43);
      await Future.wait([api.restore(), api.restore()]);
      expect(rotations, 1);
      expect(await api.storage.read(key: api.key), 'b' * 43);
      await api.logout();
      expect(await api.restore(), isNull);
    },
  );
  for (final lost in [true, false]) {
    test('expired or lost refresh cannot replay, lost=$lost', () async {
      var attempts = 0;
      final api = AuthApi(
        origin,
        MockClient((r) async {
          attempts++;
          if (lost) throw http.ClientException('connection lost');
          return http.Response('', 401);
        }),
      );
      await api.storage.write(key: api.key, value: 'a' * 43);
      await expectLater(api.restore(), throwsA(isA<AuthFailure>()));
      expect(await api.restore(), isNull);
      expect(attempts, 1);
    });
  }
  test('401 refreshes once and a second denial ends the session', () async {
    var refreshes = 0;
    final api = AuthApi(
      origin,
      MockClient((r) async {
        if (r.url.path.endsWith('/login')) return tokens('a');
        if (r.url.path.endsWith('/refresh')) {
          refreshes++;
          return tokens('b');
        }
        return http.Response('', 401);
      }),
    );
    await expectLater(
      api.login('a@example.org', 'sample'),
      throwsA(isA<AuthFailure>()),
    );
    expect(refreshes, 1);
    expect(api.signedIn, false);
    expect(await api.storage.read(key: api.key), isNull);
  });
  test(
    'revoked membership is rejected before requesting any resident data',
    () async {
      var calls = 0;
      final api = AuthApi(
        origin,
        MockClient((r) async {
          if (r.url.path.endsWith('/login')) return tokens('a');
          expect(r.url.path, '/api/v1/auth/me');
          return profile(calls++ == 0 ? [a] : [b]);
        }),
      );
      final choice = (await api.login('a@example.org', 'sample')).single;
      await expectLater(
        api.select(choice),
        throwsA(isA<AuthFailure>().having((e) => e.status, 'status', 403)),
      );
      expect(calls, 2);
    },
  );
  testWidgets(
    'switching clears the first household, rejects unrelated rows and handles denied access',
    (t) async {
      var denied = false;
      final api = AuthApi(
        origin,
        MockClient((r) async {
          switch (r.url.path) {
            case '/api/v1/auth/refresh':
              return tokens('b');
            case '/api/v1/auth/me':
              return profile([a, b]);
            case '/api/v1/residents/societies/$a':
              return ok([
                residence(a, person, 'First household'),
                residence(b, person, 'Wrong society'),
                residence(a, unit, 'Wrong person'),
              ]);
            case '/api/v1/residents/societies/$b':
              return denied
                  ? http.Response('', 403)
                  : ok([residence(b, person, 'Second household')]);
            case '/api/v1/auth/logout':
              return http.Response('', 204);
            default:
              if (r.method == 'GET' &&
                  RegExp(
                    r'^/api/v1/(properties/societies/[^/]+/units|residents/[^/]+/(family-members|emergency-contacts)|(vehicles|leases|occupancies|ownerships)/societies/[^/]+)$',
                  ).hasMatch(r.url.path)) {
                return ok([]);
              }
              fail('Unexpected request');
          }
        }),
      );
      await api.storage.write(key: api.key, value: 'a' * 43);
      await t.pumpWidget(ResidentApp(api: api));
      await t.pumpAndSettle();
      Future<void> tap(String text) async {
        final item = find.text(text);
        await t.ensureVisible(item);
        await t.tap(item);
        await t.pumpAndSettle();
      }

      await tap(a);
      expect(find.textContaining('First household'), findsOneWidget);
      expect(find.textContaining('Wrong'), findsNothing);
      await tap('Switch society');
      expect(find.textContaining('First household'), findsNothing);
      await tap(b);
      expect(find.textContaining('Second household'), findsOneWidget);
      denied = true;
      await tap('Refresh profile');
      expect(find.textContaining('Second household'), findsNothing);
      expect(find.textContaining('Access denied'), findsOneWidget);
      await tap('Sign out');
      expect(find.text('Sign in'), findsOneWidget);
    },
  );
}
