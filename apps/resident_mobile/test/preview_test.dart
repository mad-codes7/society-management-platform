import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:resident_mobile/core/auth_api.dart';
import 'package:resident_mobile/main.dart';

Future<void> open(WidgetTester t) async {
  await t.pumpWidget(const ResidentApp());
  await tap(t, 'Explore preview');
}

Future<void> tap(WidgetTester t, String text) async {
  final item = find.text(text).first;
  await t.ensureVisible(item);
  await t.pumpAndSettle();
  await t.tap(item);
  await t.pumpAndSettle();
}

void main() {
  testWidgets('a configured API removes the entire preview route', (t) async {
    FlutterSecureStorage.setMockInitialValues({});
    final api = AuthApi(
      Uri.https('resident.example.invalid'),
      MockClient((_) async => fail('unexpected request')),
    );
    await t.pumpWidget(ResidentApp(api: api));
    await t.pumpAndSettle();
    expect(find.text('Sign in'), findsOneWidget);
    expect(find.text('Explore preview'), findsNothing);
    expect(
      t.widget<MaterialApp>(find.byType(MaterialApp)).routes,
      isNot(contains('/preview')),
    );
  });
  testWidgets('quick actions and destinations work on small screens', (
    t,
  ) async {
    t.view.physicalSize = const Size(320, 640);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await open(t);
    await tap(t, 'View invoice');
    expect(find.text('Previous payments'), findsOneWidget);
    await tap(t, 'Home');
    await tap(t, 'Book facility');
    await tap(t, '10:00–12:00');
    expect(find.textContaining('No booking made'), findsOneWidget);
    await tap(t, 'Helpdesk');
    expect(find.textContaining('Water leakage'), findsOneWidget);
    await tap(t, 'More');
    expect(find.text('Society records'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
  testWidgets('draft validates, deduplicates and resets on leaving preview', (
    t,
  ) async {
    await open(t);
    await tap(t, 'Invite visitor');
    await tap(t, 'Save preview draft');
    expect(find.text('Enter a visitor name.'), findsOneWidget);
    await t.enterText(find.byType(TextFormField), 'Test Guest');
    await tap(t, 'Save preview draft');
    expect(find.text('Drafts'), findsOneWidget);
    await t.enterText(find.byType(TextFormField), ' test  guest ');
    await tap(t, 'Save preview draft');
    expect(find.text('This draft already exists.'), findsOneWidget);
    await tap(t, 'Home');
    await tap(t, 'Visitors');
    expect(find.text('Drafts'), findsOneWidget);
    await tap(t, 'Home');
    await t.pageBack();
    await t.pumpAndSettle();
    await tap(t, 'Explore preview');
    await tap(t, 'Visitors');
    expect(find.text('Drafts'), findsNothing);
  });
  for (final action in ['Approve', 'Reject']) {
    testWidgets('$action locks the sample decision and updates home', (
      t,
    ) async {
      await open(t);
      await tap(t, 'Review courier request');
      await tap(t, action);
      expect(find.text('Approve'), findsNothing);
      expect(find.text('Reject'), findsNothing);
      await tap(t, 'Home');
      expect(
        find.text(
          action == 'Approve' ? 'Courier · Approved' : 'Courier · Rejected',
        ),
        findsOneWidget,
      );
    });
  }
}
