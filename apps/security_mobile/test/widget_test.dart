import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:security_mobile/core/auth_api.dart';
import 'package:security_mobile/main.dart';
import 'package:security_mobile/offline_queue/offline_queue_db.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

const _societyA = '04100000-0000-4000-8000-000000000001';
const _societyB = '04100000-0000-4000-8000-000000000002';
const _guardUserId = '30000000-0000-4000-8000-000000000001';
const _gateId = '10100000-0000-4000-8000-000000000001';
const _assignmentId = '50100000-0000-4000-8000-000000000001';
const _deviceId = '60100000-0000-4000-8000-000000000001';

void main() {
  sqfliteFfiInit();

  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  Future<void> tapText(WidgetTester tester, String text) async {
    final target = find.text(text);
    await tester.ensureVisible(target);
    await tester.tap(target);
    await tester.pumpAndSettle();
  }

  Future<void> tapNavTab(WidgetTester tester, String label) async {
    final navItem = find.descendant(
      of: find.byType(NavigationBar),
      matching: find.text(label),
    );
    await tester.tap(navItem);
    await tester.pumpAndSettle();
  }

  testWidgets('preview mode supports multi-society isolation, tabs, and offline policy', (
    tester,
  ) async {
    final db = await OfflineQueueDb.openAtPath(
      inMemoryDatabasePath,
      factory: databaseFactoryFfiNoIsolate,
    );

    await tester.pumpWidget(SecurityApp(queueDb: () async => db));
    await tester.pumpAndSettle();

    expect(tester.widget<TextField>(find.byType(TextField).first).enabled, isFalse);
    await tapText(tester, 'Explore guard preview');

    expect(find.text('Assigned societies'), findsOneWidget);
    await tapText(tester, 'Amber Lantern Residency');
    await tapText(tester, 'Main Gate (GATE-A)');

    expect(find.byType(NavigationBar), findsOneWidget);
    expect(find.textContaining('Offline mode'), findsOneWidget);

    // Queue valid approved visitor ENTRY and EXIT.
    final queueEntryButtons = find.text('Queue ENTRY');
    await tester.ensureVisible(queueEntryButtons.first);
    await tester.tap(queueEntryButtons.first);
    await tester.pumpAndSettle();

    expect(find.textContaining('Queued ENTRY (#1) locally in SQLite.'), findsOneWidget);

    await tapText(tester, 'Queue EXIT');
    expect(find.textContaining('Queued EXIT (#2) locally in SQLite.'), findsOneWidget);

    // Unapproved visitor and expired pass cannot be queued.
    final remainingEntryButtons = find.text('Queue ENTRY');
    await tester.ensureVisible(remainingEntryButtons.first);
    await tester.tap(remainingEntryButtons.first);
    await tester.pumpAndSettle();
    expect(find.textContaining('cannot invent approvals offline'), findsOneWidget);

    await tester.ensureVisible(remainingEntryButtons.last);
    await tester.tap(remainingEntryButtons.last);
    await tester.pumpAndSettle();
    expect(find.textContaining('pass has expired'), findsOneWidget);

    // Inspect local offline queue tab.
    await tapNavTab(tester, 'Queue');
    expect(find.text('#1 • ENTRY'), findsOneWidget);
    expect(find.text('#2 • EXIT'), findsOneWidget);

    // Switch society and verify Amber queue stays isolated from Indigo.
    await tapNavTab(tester, 'Gate');
    await tapText(tester, 'Switch society');
    await tapText(tester, 'Indigo Kite Towers');
    await tapText(tester, 'Main Gate (GATE-A)');
    await tapNavTab(tester, 'Queue');
    expect(find.textContaining('No queued gate events for this gate yet'), findsOneWidget);

    await tapNavTab(tester, 'Account');
    await tapText(tester, 'Exit preview');
    expect(find.text('Guard sign-in'), findsOneWidget);
  });

  testWidgets('live sign-in integrates PR #20 gate assignment, device enrollment, authorization, and boundary checks', (
    tester,
  ) async {
    final db = await OfflineQueueDb.openAtPath(
      inMemoryDatabasePath,
      factory: databaseFactoryFfiNoIsolate,
    );
    var networkDown = false;

    final api = GuardAuthApi(
      Uri.https('guard.example.invalid'),
      MockClient((req) async {
        if (networkDown && req.url.path != '/api/v1/auth/logout') {
          throw http.ClientException('network down');
        }
        switch (req.url.path) {
          case '/api/v1/auth/login':
            return http.Response(
              jsonEncode({
                'access_token': 'guard-access',
                'refresh_token': 'r' * 43,
                'token_type': 'bearer',
                'expires_in': 900,
                'refresh_expires_at': '2030-01-01T00:00:00Z',
              }),
              200,
            );
          case '/api/v1/auth/me':
            return http.Response(
              jsonEncode({
                'user_id': _guardUserId,
                'email': 'demo.dual@example.com',
                'is_active': true,
                'is_super_admin': false,
                'memberships': [
                  {
                    'membership_id': '20000000-0000-4000-8000-000000000001',
                    'society_id': _societyA,
                    'status': 'ACTIVE',
                  },
                  {
                    'membership_id': '20000000-0000-4000-8000-000000000002',
                    'society_id': _societyB,
                    'status': 'ACTIVE',
                  },
                ],
              }),
              200,
            );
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
            expect(req.headers['X-Guard-Device-Key'], 'pair-key-001');
            return http.Response(
              jsonEncode({
                'device_id': _deviceId,
                'device_key': 'active-device-key',
                'expires_at': '2030-03-25T00:00:00Z',
              }),
              200,
            );
          case '/api/v1/societies/$_societyA/gates/$_gateId/authorize':
            expect(req.headers['X-Guard-Device-Key'], 'active-device-key');
            return http.Response(
              jsonEncode({
                'user_id': _guardUserId,
                'society_id': _societyA,
                'gate_id': _gateId,
                'assignment_id': _assignmentId,
                'device_id': _deviceId,
                'offline_admission_enabled': false,
              }),
              200,
            );
          case '/api/v1/societies/$_societyA':
            return http.Response('{"detail":"Insufficient permissions."}', 403);
          case '/api/v1/auth/logout':
            return http.Response('', 204);
          default:
            fail('Unexpected route ${req.url.path}');
        }
      }),
    );

    await tester.pumpWidget(SecurityApp(api: api, queueDb: () async => db));
    await tester.pumpAndSettle();

    await tester.enterText(
      find.byType(TextField).first,
      'demo.dual@example.com',
    );
    await tester.enterText(find.byType(TextField).last, 'DemoGuardPass123');
    await tapText(tester, 'Sign in');

    expect(find.text('Assigned societies'), findsOneWidget);
    await tapText(tester, 'Amber Lantern Residency');

    await tapText(tester, 'Verify guard role boundary');
    expect(find.textContaining('403'), findsOneWidget);

    await tapText(tester, 'Amber Main Gate (10100000)');

    // Enroll device with pairing key and authorize at gate.
    await tester.enterText(find.byType(TextField).last, 'pair-key-001');
    await tapText(tester, 'Pair & enroll device');
    expect(find.textContaining(_deviceId), findsOneWidget);

    await tapText(tester, 'Authorize at gate');
    expect(
      find.text('Authorized at gate • offline_admission_enabled: false'),
      findsOneWidget,
    );

    // Live mode must obey server offline_admission_enabled: false.
    await tapNavTab(tester, 'Visitors');
    await tester.ensureVisible(find.text('Queue ENTRY').first);
    await tester.tap(find.text('Queue ENTRY').first);
    await tester.pumpAndSettle();
    expect(find.textContaining('Offline admission is disabled by server policy'), findsOneWidget);

    networkDown = true;
    await tapText(tester, 'Check');
    expect(find.textContaining('Offline mode'), findsOneWidget);

    await tapNavTab(tester, 'Account');
    await tapText(tester, 'Sign out');
    expect(find.text('Guard sign-in'), findsOneWidget);
  });
}
