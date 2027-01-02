import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:resident_mobile/core/auth_api.dart';
import 'package:resident_mobile/main.dart';
import 'session_test.dart'
    show a, b, person, unit, origin, ok, tokens, profile, residence;

const resident = '50000000-0000-4000-8000-000000000001';

AuthApi fixture({bool denied = false, bool nonResidentOwner = false}) {
  return AuthApi(
    origin,
    MockClient((r) async {
      if (r.url.path == '/api/v1/auth/refresh') return tokens('x');
      expect(r.method, 'GET');
      expect(r.headers['Authorization'], 'Bearer access-x');
      const own = {
        'society_id': a,
        'person_id': person,
        'unit_id': unit,
        'status': 'ACTIVE',
      };
      switch (r.url.path) {
        case '/api/v1/auth/me':
          return profile([a]);
        case '/api/v1/residents/societies/$a':
          return ok(nonResidentOwner ? [] : [residence(a, person, 'Asha')]);
        case '/api/v1/properties/societies/$a/units':
          return denied
              ? http.Response('', 403)
              : ok([
                  {...own, 'unit_number': '702'},
                  {...own, 'society_id': b, 'unit_number': 'Wrong'},
                ]);
        case '/api/v1/residents/$resident/family-members':
          return ok([
            {...own, 'resident_id': resident, 'relationship': 'Sibling'},
            {...own, 'resident_id': unit, 'relationship': 'Wrong'},
          ]);
        case '/api/v1/residents/$resident/emergency-contacts':
          return ok([
            {
              ...own,
              'resident_id': resident,
              'name': 'Contact A',
              'mobile': '0000000000',
            },
            {...own, 'resident_id': resident, 'society_id': b, 'name': 'Wrong'},
          ]);
        case '/api/v1/vehicles/societies/$a':
          return denied
              ? http.Response('', 403)
              : ok([
                  {...own, 'registration_number': 'CAR-1'},
                  {...own, 'person_id': unit, 'registration_number': 'Wrong'},
                ]);
        case '/api/v1/ownerships/societies/$a':
          return ok(
            nonResidentOwner
                ? [
                    {
                      ...own,
                      'ownership_type': 'PRIMARY',
                      'share_percentage': '100',
                      'start_date': '2026-01-01',
                    },
                  ]
                : [],
          );
        case '/api/v1/leases/societies/$a':
          return ok([
            {...own, 'tenant_person_id': person, 'lease_start': '2026-01-01'},
            {...own, 'tenant_person_id': unit, 'lease_start': 'Wrong'},
          ]);
        case '/api/v1/occupancies/societies/$a':
          return ok([
            {...own, 'move_in_date': '2026-01-10'},
            {...own, 'person_id': unit, 'move_in_date': 'Wrong'},
          ]);
        default:
          fail('Unexpected route ${r.url.path}');
      }
    }),
  );
}

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  testWidgets(
    'non-resident owners can see their authorized ownership history',
    (t) async {
      final api = fixture(nonResidentOwner: true);
      await api.storage.write(key: api.key, value: 'a' * 43);
      await t.pumpWidget(ResidentApp(api: api));
      await t.pumpAndSettle();
      await t.tap(find.text(a));
      await t.pumpAndSettle();
      expect(find.text('No linked home'), findsOneWidget);
      await t.tap(find.byType(NavigationDestination).at(3));
      await t.pumpAndSettle();
      expect(find.text('Flat 702 · PRIMARY · 100%'), findsOneWidget);
    },
  );
  test(
    'denied records stay distinct from empty or authorized records',
    () async {
      final api = fixture(denied: true);
      await api.storage.write(key: api.key, value: 'a' * 43);
      final home = await api.select((await api.restore())!.single);
      expect(home.units, isEmpty);
      expect(home.errors[Section.vehicles], contains('unavailable'));
      expect(home.items[Section.ownerships], isEmpty);
      expect(home.items[Section.family]!.single.title, 'Sibling');
    },
  );
  testWidgets(
    'small phone only displays the selected resident and society across all tabs',
    (t) async {
      t.view.physicalSize = const Size(340, 720);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      final api = fixture();
      await api.storage.write(key: api.key, value: 'a' * 43);
      await t.pumpWidget(ResidentApp(api: api));
      await t.pumpAndSettle();
      await t.tap(find.text(a));
      await t.pumpAndSettle();
      expect(find.text('Flat 702'), findsOneWidget);
      expect(find.text('Welcome, Asha'), findsOneWidget);
      Future<void> tab(int index) async {
        await t.tap(find.byType(NavigationDestination).at(index));
        await t.pumpAndSettle();
        expect(find.textContaining('Wrong', findRichText: true), findsNothing);
        expect(t.takeException(), isNull);
      }

      await tab(1);
      expect(find.text('Sibling'), findsOneWidget);
      expect(find.text('Contact A'), findsOneWidget);
      await tab(2);
      expect(find.text('CAR-1'), findsOneWidget);
      await tab(3);
      expect(find.text('No records found.'), findsOneWidget);
      expect(
        find.textContaining('2026-01-01', findRichText: true),
        findsWidgets,
      );
      await t.pumpWidget(const SizedBox.shrink());
    },
  );
}
