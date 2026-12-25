import 'package:flutter_test/flutter_test.dart';
import 'package:security_mobile/core/models.dart';
import 'package:security_mobile/offline_queue/offline_queue_db.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

const _societyA = '04100000-0000-4000-8000-000000000001';
const _societyB = '04100000-0000-4000-8000-000000000002';
const _gateMain = '10100000-0000-4000-8000-000000000001';
const _gateService = '10100000-0000-4000-8000-000000000002';
const _guard1 = '90000000-0000-4000-8000-000000000001';
const _guard2 = '90000000-0000-4000-8000-000000000002';
const _visit1 = '20100000-0000-4000-8000-000000000001';
const _pass1 = '30100000-0000-4000-8000-000000000001';
const _snapshot1 = '40100000-0000-4000-8000-000000000001';
const _device1 = '60100000-0000-4000-8000-000000000001';

void main() {
  sqfliteFfiInit();

  late OfflineQueueDb queueDb;

  setUp(() async {
    queueDb = await OfflineQueueDb.openAtPath(
      inMemoryDatabasePath,
      factory: databaseFactoryFfi,
    );
  });

  tearDown(() async {
    await queueDb.close();
  });

  test('allocates monotonic device_seq, enforces replay markers, and builds PR #19 sync batch', () async {
    final entry = await queueDb.enqueueGateEvent(
      deviceId: _device1,
      guardUserId: _guard1,
      societyId: _societyA,
      gateId: _gateMain,
      visitId: _visit1,
      passId: _pass1,
      passVersion: 1,
      eventType: 'ENTRY',
      snapshotId: _snapshot1,
      elapsedMs: 1000,
      isApproved: true,
      isPassExpired: false,
      sessionExpired: false,
      qrProof: 'synthetic-signed-qr',
    );

    expect(entry.deviceSeq, 1);
    expect(entry.status, QueueEventStatus.pending);
    expect(entry.qrProof, 'synthetic-signed-qr');

    // Duplicate ENTRY for same pass version must fail without burning device_seq.
    await expectLater(
      queueDb.enqueueGateEvent(
        deviceId: _device1,
        guardUserId: _guard1,
        societyId: _societyA,
        gateId: _gateMain,
        visitId: _visit1,
        passId: _pass1,
        passVersion: 1,
        eventType: 'ENTRY',
        snapshotId: _snapshot1,
        elapsedMs: 1500,
        isApproved: true,
        isPassExpired: false,
        sessionExpired: false,
        qrProof: 'synthetic-signed-qr',
      ),
      throwsA(isA<DuplicateReplayException>()),
    );

    final exit = await queueDb.enqueueGateEvent(
      deviceId: _device1,
      guardUserId: _guard1,
      societyId: _societyA,
      gateId: _gateMain,
      visitId: _visit1,
      passId: _pass1,
      passVersion: 1,
      eventType: 'EXIT',
      entryEventId: entry.eventId,
      snapshotId: _snapshot1,
      elapsedMs: 5000,
      isApproved: true,
      isPassExpired: false,
      sessionExpired: false,
    );

    expect(exit.deviceSeq, 2);
    expect(exit.entryEventId, entry.eventId);

    final batch = await queueDb.buildSyncBatch(
      societyId: _societyA,
      gateId: _gateMain,
      deviceId: _device1,
    );
    expect(batch['device_id'], _device1);
    final events = batch['events']! as List<Map<String, Object?>>;
    expect(events.length, 2);
    expect(events[0]['device_seq'], 1);
    expect(events[0]['type'], 'ENTRY');
    expect(events[0]['qr_proof'], 'synthetic-signed-qr');
    expect(events[1]['device_seq'], 2);
    expect(events[1]['type'], 'EXIT');
    expect(events[1]['entry_event_id'], entry.eventId);
  });

  test('enforces offline policy boundaries including offline_admission_enabled', () async {
    await expectLater(
      queueDb.enqueueGateEvent(
        deviceId: _device1,
        guardUserId: _guard1,
        societyId: _societyA,
        gateId: _gateMain,
        visitId: _visit1,
        passId: _pass1,
        passVersion: 1,
        eventType: 'ENTRY',
        snapshotId: _snapshot1,
        elapsedMs: 100,
        isApproved: true,
        isPassExpired: false,
        sessionExpired: false,
        offlineAdmissionEnabled: false,
      ),
      throwsA(isA<OfflinePolicyException>()),
    );

    await expectLater(
      queueDb.enqueueGateEvent(
        deviceId: _device1,
        guardUserId: _guard1,
        societyId: _societyA,
        gateId: _gateMain,
        visitId: _visit1,
        passId: _pass1,
        passVersion: 1,
        eventType: 'ENTRY',
        snapshotId: _snapshot1,
        elapsedMs: 100,
        isApproved: false,
        isPassExpired: false,
        sessionExpired: false,
      ),
      throwsA(isA<OfflinePolicyException>()),
    );

    await expectLater(
      queueDb.enqueueGateEvent(
        deviceId: _device1,
        guardUserId: _guard1,
        societyId: _societyA,
        gateId: _gateMain,
        visitId: _visit1,
        passId: _pass1,
        passVersion: 1,
        eventType: 'ENTRY',
        snapshotId: _snapshot1,
        elapsedMs: 100,
        isApproved: true,
        isPassExpired: true,
        sessionExpired: false,
      ),
      throwsA(isA<OfflinePolicyException>()),
    );

    await expectLater(
      queueDb.enqueueGateEvent(
        deviceId: _device1,
        guardUserId: _guard1,
        societyId: _societyA,
        gateId: _gateMain,
        visitId: _visit1,
        passId: _pass1,
        passVersion: 1,
        eventType: 'ENTRY',
        snapshotId: _snapshot1,
        elapsedMs: 100,
        isApproved: true,
        isPassExpired: false,
        sessionExpired: true,
      ),
      throwsA(isA<OfflinePolicyException>()),
    );

    await expectLater(
      queueDb.enqueueGateEvent(
        deviceId: _device1,
        guardUserId: _guard1,
        societyId: _societyA,
        gateId: _gateMain,
        visitId: _visit1,
        passId: _pass1,
        passVersion: 1,
        eventType: 'EXIT',
        snapshotId: _snapshot1,
        elapsedMs: 100,
        isApproved: true,
        isPassExpired: false,
        sessionExpired: false,
      ),
      throwsA(isA<OfflinePolicyException>()),
    );
  });

  test('partitions by society, gate, and guard and tracks sync outcomes', () async {
    final eventA = await queueDb.enqueueGateEvent(
      deviceId: _device1,
      guardUserId: _guard1,
      societyId: _societyA,
      gateId: _gateMain,
      visitId: _visit1,
      passId: _pass1,
      passVersion: 1,
      eventType: 'ENTRY',
      snapshotId: _snapshot1,
      elapsedMs: 500,
      isApproved: true,
      isPassExpired: false,
      sessionExpired: false,
      qrProof: 'proof-a',
    );

    final eventB = await queueDb.enqueueGateEvent(
      deviceId: _device1,
      guardUserId: _guard2,
      societyId: _societyB,
      gateId: _gateService,
      visitId: _visit1,
      passId: _pass1,
      passVersion: 1,
      eventType: 'ENTRY',
      snapshotId: _snapshot1,
      elapsedMs: 700,
      isApproved: true,
      isPassExpired: false,
      sessionExpired: false,
      qrProof: 'proof-b',
    );

    final societyAEvents = await queueDb.listEvents(
      societyId: _societyA,
      gateId: _gateMain,
    );
    expect(societyAEvents.map((e) => e.eventId), [eventA.eventId]);
    expect(societyAEvents.single.guardUserId, _guard1);

    await queueDb.markSyncOutcome(
      eventId: eventA.eventId,
      status: QueueEventStatus.synced,
      appliedAtUtc: DateTime.utc(2026, 12, 25, 10, 0),
    );
    await queueDb.markSyncOutcome(
      eventId: eventB.eventId,
      status: QueueEventStatus.conflict,
      errorCode: 'pass_revoked',
      errorMessage: 'Pass was revoked before capture.',
      incrementRetry: true,
    );

    final updatedA = (await queueDb.listEvents(societyId: _societyA)).single;
    final updatedB = (await queueDb.listEvents(societyId: _societyB)).single;

    expect(updatedA.status, QueueEventStatus.synced);
    expect(updatedA.qrProof, isNull);
    expect(updatedB.status, QueueEventStatus.conflict);
    expect(updatedB.retryCount, 1);
    expect(updatedB.lastErrorCode, 'pass_revoked');
  });
}
