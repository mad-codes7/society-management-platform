import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:sqflite/sqflite.dart';

import '../core/models.dart';

enum QueueEventStatus { pending, synced, rejected, conflict }

extension QueueEventStatusDb on QueueEventStatus {
  String get dbValue => switch (this) {
    QueueEventStatus.pending => 'PENDING',
    QueueEventStatus.synced => 'SYNCED',
    QueueEventStatus.rejected => 'REJECTED',
    QueueEventStatus.conflict => 'CONFLICT',
  };

  static QueueEventStatus fromDb(String raw) => switch (raw) {
    'PENDING' => QueueEventStatus.pending,
    'SYNCED' => QueueEventStatus.synced,
    'REJECTED' => QueueEventStatus.rejected,
    'CONFLICT' => QueueEventStatus.conflict,
    _ => throw FormatException('Unknown offline event status: $raw'),
  };
}

@immutable
class QueuedGateEvent {
  const QueuedGateEvent({
    required this.eventId,
    required this.deviceId,
    required this.deviceSeq,
    required this.guardUserId,
    required this.societyId,
    required this.gateId,
    required this.visitId,
    required this.passId,
    required this.passVersion,
    required this.eventType,
    required this.entryEventId,
    required this.snapshotId,
    required this.capturedAtUtc,
    required this.elapsedMs,
    required this.qrProof,
    required this.status,
    required this.retryCount,
    required this.lastErrorCode,
    required this.lastErrorMessage,
    required this.appliedAtUtc,
    required this.createdAtUtc,
  });

  final String eventId;
  final String deviceId;
  final int deviceSeq;
  final String guardUserId;
  final String societyId;
  final String gateId;
  final String visitId;
  final String passId;
  final int passVersion;
  final String eventType;
  final String? entryEventId;
  final String snapshotId;
  final DateTime capturedAtUtc;
  final int elapsedMs;
  final String? qrProof;
  final QueueEventStatus status;
  final int retryCount;
  final String? lastErrorCode;
  final String? lastErrorMessage;
  final DateTime? appliedAtUtc;
  final DateTime createdAtUtc;

  factory QueuedGateEvent.fromMap(Map<String, Object?> row) {
    return QueuedGateEvent(
      eventId: row['event_id']! as String,
      deviceId: row['device_id']! as String,
      deviceSeq: row['device_seq']! as int,
      guardUserId: row['guard_user_id']! as String,
      societyId: row['society_id']! as String,
      gateId: row['gate_id']! as String,
      visitId: row['visit_id']! as String,
      passId: row['pass_id']! as String,
      passVersion: row['pass_version']! as int,
      eventType: row['event_type']! as String,
      entryEventId: row['entry_event_id'] as String?,
      snapshotId: row['snapshot_id']! as String,
      capturedAtUtc: DateTime.parse(row['captured_at_utc']! as String),
      elapsedMs: row['elapsed_ms']! as int,
      qrProof: row['qr_proof'] as String?,
      status: QueueEventStatusDb.fromDb(row['status']! as String),
      retryCount: row['retry_count']! as int,
      lastErrorCode: row['last_error_code'] as String?,
      lastErrorMessage: row['last_error_message'] as String?,
      appliedAtUtc: row['applied_at_utc'] != null
          ? DateTime.parse(row['applied_at_utc']! as String)
          : null,
      createdAtUtc: DateTime.parse(row['created_at_utc']! as String),
    );
  }

  /// Serializes this event to the PR #19 `events:sync` item schema.
  Map<String, Object?> toSyncPayload() => {
    'event_id': eventId,
    'device_seq': deviceSeq,
    'type': eventType,
    if (entryEventId != null) 'entry_event_id': entryEventId,
    'visit_id': visitId,
    'pass_id': passId,
    'pass_version': passVersion,
    'snapshot_id': snapshotId,
    'captured_at': capturedAtUtc.toUtc().toIso8601String(),
    'elapsed_ms': elapsedMs,
    if (qrProof != null) 'qr_proof': qrProof,
  };
}

class DuplicateReplayException implements Exception {
  const DuplicateReplayException(this.message);
  final String message;

  @override
  String toString() => message;
}

class OfflineQueueDb {
  OfflineQueueDb._(this._db);

  final Database _db;

  static const int schemaVersion = 1;

  static Future<OfflineQueueDb> openDefault({
    DatabaseFactory? factory,
    String fileName = 'security_offline_queue.db',
  }) async {
    final activeFactory = factory ?? databaseFactory;
    final path = fileName == inMemoryDatabasePath
        ? inMemoryDatabasePath
        : p.join(await activeFactory.getDatabasesPath(), fileName);
    return openAtPath(path, factory: activeFactory);
  }

  static Future<OfflineQueueDb> openAtPath(
    String path, {
    DatabaseFactory? factory,
  }) async {
    final activeFactory = factory ?? databaseFactory;
    final db = await activeFactory.openDatabase(
      path,
      options: OpenDatabaseOptions(
        version: schemaVersion,
        onConfigure: (database) async {
          await database.execute('PRAGMA foreign_keys = ON');
        },
        onCreate: (database, version) async {
          await database.execute('''
            CREATE TABLE device_sync_state (
              device_id TEXT PRIMARY KEY,
              next_device_seq INTEGER NOT NULL CHECK (next_device_seq >= 1)
            )
          ''');
          await database.execute('''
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
              event_type TEXT NOT NULL CHECK (event_type IN ('ENTRY', 'EXIT')),
              entry_event_id TEXT,
              snapshot_id TEXT NOT NULL,
              captured_at_utc TEXT NOT NULL,
              elapsed_ms INTEGER NOT NULL CHECK (elapsed_ms >= 0),
              qr_proof TEXT,
              status TEXT NOT NULL CHECK (status IN ('PENDING', 'SYNCED', 'REJECTED', 'CONFLICT')),
              retry_count INTEGER NOT NULL DEFAULT 0,
              last_error_code TEXT,
              last_error_message TEXT,
              applied_at_utc TEXT,
              created_at_utc TEXT NOT NULL,
              UNIQUE (device_id, device_seq),
              CHECK (
                (event_type = 'ENTRY' AND entry_event_id IS NULL) OR
                (event_type = 'EXIT' AND entry_event_id IS NOT NULL)
              )
            )
          ''');
          await database.execute('''
            CREATE INDEX ix_offline_gate_events_scope
            ON offline_gate_events (society_id, gate_id, status, device_seq)
          ''');
          await database.execute('''
            CREATE TABLE local_replay_markers (
              society_id TEXT NOT NULL,
              gate_id TEXT NOT NULL,
              visit_id TEXT NOT NULL,
              pass_version INTEGER NOT NULL,
              event_type TEXT NOT NULL CHECK (event_type IN ('ENTRY', 'EXIT')),
              event_id TEXT NOT NULL,
              created_at_utc TEXT NOT NULL,
              PRIMARY KEY (society_id, gate_id, visit_id, pass_version, event_type),
              FOREIGN KEY (event_id) REFERENCES offline_gate_events (event_id) ON DELETE CASCADE
            )
          ''');
        },
      ),
    );
    return OfflineQueueDb._(db);
  }

  Future<QueuedGateEvent> enqueueGateEvent({
    required String deviceId,
    required String guardUserId,
    required String societyId,
    required String gateId,
    required String visitId,
    required String passId,
    required int passVersion,
    required String eventType,
    required String snapshotId,
    required int elapsedMs,
    required bool isApproved,
    required bool isPassExpired,
    required bool sessionExpired,
    bool offlineAdmissionEnabled = true,
    String? entryEventId,
    String? qrProof,
    DateTime? capturedAtUtc,
  }) async {
    OfflineQueuePolicy.validateGateAction(
      eventType: eventType,
      isApproved: isApproved,
      isPassExpired: isPassExpired,
      sessionExpired: sessionExpired,
      offlineAdmissionEnabled: offlineAdmissionEnabled,
      entryEventId: entryEventId,
    );

    final captured = (capturedAtUtc ?? DateTime.now()).toUtc();
    final created = DateTime.now().toUtc();
    final eventId = generateUuidV4();

    try {
      return await _db.transaction((txn) async {
        final stateRows = await txn.query(
          'device_sync_state',
          columns: ['next_device_seq'],
          where: 'device_id = ?',
          whereArgs: [deviceId],
          limit: 1,
        );
        final int seq;
        if (stateRows.isEmpty) {
          seq = 1;
          await txn.insert('device_sync_state', {
            'device_id': deviceId,
            'next_device_seq': 2,
          });
        } else {
          seq = stateRows.first['next_device_seq']! as int;
          await txn.update(
            'device_sync_state',
            {'next_device_seq': seq + 1},
            where: 'device_id = ?',
            whereArgs: [deviceId],
          );
        }

        final row = <String, Object?>{
          'event_id': eventId,
          'device_id': deviceId,
          'device_seq': seq,
          'guard_user_id': guardUserId,
          'society_id': societyId,
          'gate_id': gateId,
          'visit_id': visitId,
          'pass_id': passId,
          'pass_version': passVersion,
          'event_type': eventType,
          'entry_event_id': entryEventId,
          'snapshot_id': snapshotId,
          'captured_at_utc': captured.toIso8601String(),
          'elapsed_ms': elapsedMs,
          'qr_proof': qrProof,
          'status': QueueEventStatus.pending.dbValue,
          'retry_count': 0,
          'last_error_code': null,
          'last_error_message': null,
          'applied_at_utc': null,
          'created_at_utc': created.toIso8601String(),
        };

        await txn.insert('offline_gate_events', row);
        await txn.insert('local_replay_markers', {
          'society_id': societyId,
          'gate_id': gateId,
          'visit_id': visitId,
          'pass_version': passVersion,
          'event_type': eventType,
          'event_id': eventId,
          'created_at_utc': created.toIso8601String(),
        });

        return QueuedGateEvent.fromMap(row);
      });
    } on DatabaseException catch (error) {
      if (error.isUniqueConstraintError()) {
        throw DuplicateReplayException(
          'A $eventType event for this pass version is already queued at this gate.',
        );
      }
      rethrow;
    }
  }

  Future<List<QueuedGateEvent>> listEvents({
    required String societyId,
    String? gateId,
    String? guardUserId,
    QueueEventStatus? status,
  }) async {
    final clauses = <String>['society_id = ?'];
    final args = <Object?>[societyId];
    if (gateId != null) {
      clauses.add('gate_id = ?');
      args.add(gateId);
    }
    if (guardUserId != null) {
      clauses.add('guard_user_id = ?');
      args.add(guardUserId);
    }
    if (status != null) {
      clauses.add('status = ?');
      args.add(status.dbValue);
    }

    final rows = await _db.query(
      'offline_gate_events',
      where: clauses.join(' AND '),
      whereArgs: args,
      orderBy: 'device_seq ASC',
    );
    return rows.map(QueuedGateEvent.fromMap).toList(growable: false);
  }

  Future<int> countPending({
    required String societyId,
    String? gateId,
  }) async {
    final clauses = <String>['society_id = ?', 'status = ?'];
    final args = <Object?>[societyId, QueueEventStatus.pending.dbValue];
    if (gateId != null) {
      clauses.add('gate_id = ?');
      args.add(gateId);
    }
    final result = await _db.rawQuery(
      'SELECT COUNT(*) AS cnt FROM offline_gate_events WHERE ${clauses.join(' AND ')}',
      args,
    );
    return (result.first['cnt'] as int?) ?? 0;
  }

  /// Builds the oldest-first PR #19 `events:sync` payload (capped at 50 items).
  Future<Map<String, Object?>> buildSyncBatch({
    required String societyId,
    required String gateId,
    required String deviceId,
    int limit = OfflineQueuePolicy.maxSyncBatchSize,
  }) async {
    final bounded = limit.clamp(1, OfflineQueuePolicy.maxSyncBatchSize);
    final rows = await _db.query(
      'offline_gate_events',
      where: 'society_id = ? AND gate_id = ? AND device_id = ? AND status = ?',
      whereArgs: [
        societyId,
        gateId,
        deviceId,
        QueueEventStatus.pending.dbValue,
      ],
      orderBy: 'device_seq ASC',
      limit: bounded,
    );
    return {
      'device_id': deviceId,
      'events': rows
          .map((row) => QueuedGateEvent.fromMap(row).toSyncPayload())
          .toList(growable: false),
    };
  }

  Future<void> markSyncOutcome({
    required String eventId,
    required QueueEventStatus status,
    DateTime? appliedAtUtc,
    String? errorCode,
    String? errorMessage,
    bool incrementRetry = false,
  }) async {
    await _db.transaction((txn) async {
      final rows = await txn.query(
        'offline_gate_events',
        columns: ['retry_count'],
        where: 'event_id = ?',
        whereArgs: [eventId],
        limit: 1,
      );
      if (rows.isEmpty) return;

      final currentRetries = rows.first['retry_count']! as int;
      final purgeProof = status == QueueEventStatus.synced;
      final updates = <String, Object?>{
        'status': status.dbValue,
        'retry_count': incrementRetry ? currentRetries + 1 : currentRetries,
        'last_error_code': errorCode,
        'last_error_message': errorMessage,
        'applied_at_utc': appliedAtUtc?.toUtc().toIso8601String(),
      };
      if (purgeProof) {
        updates['qr_proof'] = null;
      }

      await txn.update(
        'offline_gate_events',
        updates,
        where: 'event_id = ?',
        whereArgs: [eventId],
      );
    });
  }

  Future<void> close() => _db.close();
}

final Random _secureRandom = Random.secure();

String generateUuidV4() {
  final bytes = List<int>.generate(16, (_) => _secureRandom.nextInt(256));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-'
      '${hex.substring(8, 12)}-'
      '${hex.substring(12, 16)}-'
      '${hex.substring(16, 20)}-'
      '${hex.substring(20, 32)}';
}
