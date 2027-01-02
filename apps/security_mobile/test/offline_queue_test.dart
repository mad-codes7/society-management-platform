import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path/path.dart' as p;
import 'package:security_mobile/core/models.dart';
import 'package:security_mobile/offline_queue/offline_queue_db.dart';
import 'package:security_mobile/offline_queue/qr_evidence_cipher.dart';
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
const _device2 = '60100000-0000-4000-8000-000000000002';

void main() {
  sqfliteFfiInit();

  late OfflineQueueDb queueDb;
  late QrEvidenceCipher cipher;

  setUp(() async {
    FlutterSecureStorage.setMockInitialValues({});
    cipher = QrEvidenceCipher(storage: const FlutterSecureStorage());
    queueDb = await OfflineQueueDb.openAtPath(
      inMemoryDatabasePath,
      factory: databaseFactoryFfi,
      qrCipher: cipher,
    );
  });

  tearDown(() async {
    await queueDb.close();
  });

  test('concurrent first writes share one QR evidence key', () async {
    final second = QrEvidenceCipher(storage: const FlutterSecureStorage());
    final proofs = await Future.wait([
      cipher.encrypt('first', associatedData: 'a'),
      second.encrypt('second', associatedData: 'b'),
    ]);
    expect(await second.decrypt(proofs.first, associatedData: 'a'), 'first');
    expect(await cipher.decrypt(proofs.last, associatedData: 'b'), 'second');
  });

  test('offline admission is disabled by default', () async {
    await expectLater(
      queueDb.enqueueGateEvent(
        source: QueueEventSource.operational,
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
      ),
      throwsA(isA<OfflinePolicyException>()),
    );
  });

  test(
    'encrypts QR evidence at rest with AES-256-GCM and decrypts only in buildSyncBatch',
    () async {
      final entry = await queueDb.enqueueGateEvent(
        source: QueueEventSource.operational,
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
        offlineAdmissionEnabled: true,
        qrProof: 'synthetic-signed-qr-secret',
      );

      expect(entry.deviceSeq, 1);
      expect(entry.hasQrProof, isTrue);
      expect(entry.qrProofEncrypted, startsWith('v1:'));
      expect(
        entry.qrProofEncrypted,
        isNot(contains('synthetic-signed-qr-secret')),
      );

      // Mismatched AAD must fail decryption.
      await expectLater(
        cipher.decrypt(entry.qrProofEncrypted!, associatedData: 'tampered-aad'),
        throwsA(anything),
      );

      final exit = await queueDb.enqueueGateEvent(
        source: QueueEventSource.operational,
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
        offlineAdmissionEnabled: true,
      );

      final batch = await queueDb.buildSyncBatch(
        guardUserId: _guard1,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
      );
      final events = batch['events']! as List<Map<String, Object?>>;
      expect(events.length, 2);
      expect(events[0]['qr_proof'], 'synthetic-signed-qr-secret');
      expect(events[1]['entry_event_id'], entry.eventId);

      // Duplicate ENTRY for same pass version fails without consuming device_seq.
      await expectLater(
        queueDb.enqueueGateEvent(
          source: QueueEventSource.operational,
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
          offlineAdmissionEnabled: true,
        ),
        throwsA(isA<DuplicateReplayException>()),
      );
      expect(exit.deviceSeq, 2);
    },
  );

  test(
    'separates PREVIEW from OPERATIONAL and strictly scopes by guard, device, society, and gate',
    () async {
      final opA = await queueDb.enqueueGateEvent(
        source: QueueEventSource.operational,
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
        offlineAdmissionEnabled: true,
        qrProof: 'op-proof',
      );

      // Preview event for the SAME visit/pass version must NOT collide with OPERATIONAL.
      await queueDb.enqueueGateEvent(
        source: QueueEventSource.preview,
        deviceId: _device1,
        guardUserId: _guard1,
        societyId: _societyA,
        gateId: _gateMain,
        visitId: _visit1,
        passId: _pass1,
        passVersion: 1,
        eventType: 'ENTRY',
        snapshotId: _snapshot1,
        elapsedMs: 550,
        isApproved: true,
        isPassExpired: false,
        sessionExpired: false,
        offlineAdmissionEnabled: true,
        qrProof: 'preview-proof',
      );

      // Different guard / device / society / gate.
      await queueDb.enqueueGateEvent(
        source: QueueEventSource.operational,
        deviceId: _device2,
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
        offlineAdmissionEnabled: true,
        qrProof: 'other-proof',
      );

      // Guard 1 / Device 1 operational batch contains ONLY opA.
      final batch1 = await queueDb.buildSyncBatch(
        guardUserId: _guard1,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
      );
      expect((batch1['events']! as List).length, 1);
      expect(
        ((batch1['events']! as List).single as Map)['event_id'],
        opA.eventId,
      );

      // Wrong guard ID returns empty list and cannot mutate opA.
      expect(
        await queueDb.listEvents(
          source: QueueEventSource.operational,
          guardUserId: _guard2,
          deviceId: _device1,
          societyId: _societyA,
          gateId: _gateMain,
        ),
        isEmpty,
      );
      await queueDb.markSyncOutcome(
        source: QueueEventSource.operational,
        guardUserId: _guard2,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
        eventId: opA.eventId,
        status: QueueEventStatus.synced,
      );
      expect(
        await queueDb.countPending(
          source: QueueEventSource.operational,
          guardUserId: _guard1,
          deviceId: _device1,
          societyId: _societyA,
          gateId: _gateMain,
        ),
        1,
      );

      // Matching scope marks SYNCED and purges encrypted QR proof.
      await queueDb.markSyncOutcome(
        source: QueueEventSource.operational,
        guardUserId: _guard1,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
        eventId: opA.eventId,
        status: QueueEventStatus.synced,
        appliedAtUtc: DateTime.utc(2026, 12, 29, 10, 0),
      );
      // A late retry acknowledgement cannot reopen a terminal event or restore its evidence.
      await queueDb.markSyncOutcome(
        source: QueueEventSource.operational,
        guardUserId: _guard1,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
        eventId: opA.eventId,
        status: QueueEventStatus.pending,
        incrementRetry: true,
      );
      final updated = (await queueDb.listEvents(
        source: QueueEventSource.operational,
        guardUserId: _guard1,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
      )).single;
      expect(updated.status, QueueEventStatus.synced);
      expect(updated.hasQrProof, isFalse);
      expect(updated.retryCount, 0);
    },
  );

  test(
    'migrates v1 SQLite rows into quarantined PREVIEW and strips plaintext qr_proof',
    () async {
      final tempDir = await Directory.systemTemp.createTemp('sec_queue_v1_');
      final dbPath = p.join(tempDir.path, 'legacy.db');
      addTearDown(() async => tempDir.delete(recursive: true));

      final v1 = await databaseFactoryFfi.openDatabase(
        dbPath,
        options: OpenDatabaseOptions(
          version: 1,
          onCreate: (db, _) async {
            await db.execute('''
            CREATE TABLE device_sync_state (
              device_id TEXT PRIMARY KEY,
              next_device_seq INTEGER NOT NULL
            )
          ''');
            await db.execute('''
            CREATE TABLE offline_gate_events (
              event_id TEXT PRIMARY KEY,
              device_id TEXT NOT NULL,
              device_seq INTEGER NOT NULL,
              guard_user_id TEXT NOT NULL,
              society_id TEXT NOT NULL,
              gate_id TEXT NOT NULL,
              visit_id TEXT NOT NULL,
              pass_id TEXT NOT NULL,
              pass_version INTEGER NOT NULL,
              event_type TEXT NOT NULL,
              entry_event_id TEXT,
              snapshot_id TEXT NOT NULL,
              captured_at_utc TEXT NOT NULL,
              elapsed_ms INTEGER NOT NULL,
              qr_proof TEXT,
              status TEXT NOT NULL,
              retry_count INTEGER NOT NULL DEFAULT 0,
              last_error_code TEXT,
              last_error_message TEXT,
              applied_at_utc TEXT,
              created_at_utc TEXT NOT NULL
            )
          ''');
            await db.execute('''
            CREATE TABLE local_replay_markers (
              society_id TEXT NOT NULL,
              gate_id TEXT NOT NULL,
              visit_id TEXT NOT NULL,
              pass_version INTEGER NOT NULL,
              event_type TEXT NOT NULL,
              event_id TEXT NOT NULL,
              created_at_utc TEXT NOT NULL,
              PRIMARY KEY (society_id, gate_id, visit_id, pass_version, event_type)
            )
          ''');
            await db.insert('offline_gate_events', {
              'event_id': 'legacy-event-1',
              'device_id': _device1,
              'device_seq': 1,
              'guard_user_id': _guard1,
              'society_id': _societyA,
              'gate_id': _gateMain,
              'visit_id': _visit1,
              'pass_id': _pass1,
              'pass_version': 1,
              'event_type': 'ENTRY',
              'entry_event_id': null,
              'snapshot_id': _snapshot1,
              'captured_at_utc': '2026-12-25T10:00:00Z',
              'elapsed_ms': 100,
              'qr_proof': 'legacy-plaintext-qr',
              'status': 'PENDING',
              'retry_count': 0,
              'last_error_code': null,
              'last_error_message': null,
              'applied_at_utc': null,
              'created_at_utc': '2026-12-25T10:00:00Z',
            });
          },
        ),
      );
      await v1.close();

      final upgraded = await OfflineQueueDb.openAtPath(
        dbPath,
        factory: databaseFactoryFfi,
        qrCipher: cipher,
      );
      addTearDown(upgraded.close);

      final opBatch = await upgraded.buildSyncBatch(
        guardUserId: _guard1,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
      );
      expect(opBatch['events'], isEmpty);

      final previewRows = await upgraded.listEvents(
        source: QueueEventSource.preview,
        guardUserId: _guard1,
        deviceId: _device1,
        societyId: _societyA,
        gateId: _gateMain,
      );
      expect(previewRows.single.hasQrProof, isFalse);
      expect(
        previewRows.single.lastErrorCode,
        'legacy_unencrypted_proof_cleared',
      );
    },
  );
}
