import 'package:flutter/foundation.dart';

@immutable
class GuardMembership {
  const GuardMembership({
    required this.id,
    required this.societyId,
    this.societyName,
    this.roles = const [],
    this.permissions = const [],
    this.hasGrantsContext = false,
  });

  final String id;
  final String societyId;
  final String? societyName;
  final List<String> roles;
  final List<String> permissions;
  final bool hasGrantsContext;

  bool get canOperateGate => permissions.contains('visitor:gate:operate');

  String get displaySocietyName {
    final trimmed = societyName?.trim();
    if (trimmed != null && trimmed.isNotEmpty) {
      return trimmed;
    }
    return switch (societyId) {
      '04100000-0000-4000-8000-000000000001' => 'Amber Lantern Residency',
      '04100000-0000-4000-8000-000000000002' => 'Indigo Kite Towers',
      _ => 'Society ${societyId.substring(0, 8)}',
    };
  }
}

@immutable
class GuardSessionInfo {
  const GuardSessionInfo({required this.userId, required this.memberships});

  final String userId;
  final List<GuardMembership> memberships;
}

@immutable
class GateSummary {
  const GateSummary({
    required this.gateId,
    required this.societyId,
    required this.name,
    required this.code,
    this.assignmentId,
    this.assignmentStatus = 'ACTIVE',
    this.isPreviewMock = true,
  });

  final String gateId;
  final String societyId;
  final String name;
  final String code;
  final String? assignmentId;
  final String assignmentStatus;
  final bool isPreviewMock;
}

@immutable
class EnrolledDeviceInfo {
  const EnrolledDeviceInfo({required this.deviceId, required this.expiresAt});

  final String deviceId;
  final DateTime expiresAt;
}

@immutable
class GateAuthorization {
  const GateAuthorization({
    required this.userId,
    required this.societyId,
    required this.gateId,
    required this.assignmentId,
    required this.deviceId,
    required this.offlineAdmissionEnabled,
  });

  final String userId;
  final String societyId;
  final String gateId;
  final String assignmentId;
  final String deviceId;
  final bool offlineAdmissionEnabled;
}

@immutable
class GateSnapshotStatus {
  const GateSnapshotStatus({
    required this.policyVersion,
    required this.expiresAt,
  });

  final int policyVersion;
  final DateTime expiresAt;
}

@immutable
class ExpectedVisitor {
  const ExpectedVisitor({
    required this.visitId,
    required this.passId,
    required this.passVersion,
    required this.snapshotId,
    required this.visitorName,
    required this.purpose,
    required this.unitLabel,
    required this.hostLabel,
    required this.windowLabel,
    required this.isApproved,
    required this.isPassExpired,
    this.isPreviewMock = true,
  });

  final String visitId;
  final String passId;
  final int passVersion;
  final String snapshotId;
  final String visitorName;
  final String purpose;
  final String unitLabel;
  final String hostLabel;
  final String windowLabel;
  final bool isApproved;
  final bool isPassExpired;
  final bool isPreviewMock;
}

class OfflinePolicyException implements Exception {
  const OfflinePolicyException(this.message);
  final String message;

  @override
  String toString() => message;
}

/// Enforces CK-02 and PR #19 / PR #20 offline guard policy rules before queueing.
class OfflineQueuePolicy {
  static const int maxSyncBatchSize = 50;
  static const Duration maxSyncDelay = Duration(hours: 24);
  static const Set<String> allowedEventTypes = {'ENTRY', 'EXIT'};

  static void validateGateAction({
    required String eventType,
    required bool isApproved,
    required bool isPassExpired,
    required bool sessionExpired,
    bool offlineAdmissionEnabled = false,
    String? entryEventId,
  }) {
    if (!offlineAdmissionEnabled) {
      throw const OfflinePolicyException(
        'Offline admission is disabled by server policy (offline_admission_enabled: false).',
      );
    }
    if (sessionExpired) {
      throw const OfflinePolicyException(
        'Guard session expired. Sign in online before recording gate events.',
      );
    }
    if (!allowedEventTypes.contains(eventType)) {
      throw OfflinePolicyException(
        'Event type "$eventType" is not permitted offline.',
      );
    }
    if (!isApproved) {
      throw const OfflinePolicyException(
        'Visitor pass is not approved. Guards cannot invent approvals offline.',
      );
    }
    if (eventType == 'ENTRY' && isPassExpired) {
      throw const OfflinePolicyException(
        'Visitor pass has expired. Admission is blocked.',
      );
    }
    if (eventType == 'EXIT' &&
        (entryEventId == null || entryEventId.trim().isEmpty)) {
      throw const OfflinePolicyException(
        'Exit events must reference an existing entry event.',
      );
    }
  }
}

List<GateSummary> previewGatesForSociety(String societyId) => [
  GateSummary(
    gateId: '10100000-0000-4000-8000-000000000001',
    societyId: societyId,
    name: 'Main Gate',
    code: 'GATE-A',
  ),
  GateSummary(
    gateId: '10100000-0000-4000-8000-000000000002',
    societyId: societyId,
    name: 'Service & Delivery Gate',
    code: 'GATE-B',
  ),
];

List<ExpectedVisitor> previewExpectedVisitors(String societyId) => [
  ExpectedVisitor(
    visitId: '20100000-0000-4000-8000-000000000001',
    passId: '30100000-0000-4000-8000-000000000001',
    passVersion: 1,
    snapshotId: '40100000-0000-4000-8000-${societyId.substring(24)}',
    visitorName: 'Rohan Mehta',
    purpose: 'Guest',
    unitLabel: 'Tower A • 804',
    hostLabel: 'Ananya Deshmukh',
    windowLabel: '18:00 – 21:00',
    isApproved: true,
    isPassExpired: false,
  ),
  ExpectedVisitor(
    visitId: '20100000-0000-4000-8000-000000000002',
    passId: '30100000-0000-4000-8000-000000000002',
    passVersion: 1,
    snapshotId: '40100000-0000-4000-8000-${societyId.substring(24)}',
    visitorName: 'Vikram Courier',
    purpose: 'Delivery',
    unitLabel: 'Tower B • 202',
    hostLabel: 'Pending host decision',
    windowLabel: 'Awaiting approval',
    isApproved: false,
    isPassExpired: false,
  ),
  ExpectedVisitor(
    visitId: '20100000-0000-4000-8000-000000000003',
    passId: '30100000-0000-4000-8000-000000000003',
    passVersion: 1,
    snapshotId: '40100000-0000-4000-8000-${societyId.substring(24)}',
    visitorName: 'Suresh Electrician',
    purpose: 'Maintenance',
    unitLabel: 'Tower A • 103',
    hostLabel: 'Expired yesterday',
    windowLabel: 'Pass expired',
    isApproved: true,
    isPassExpired: true,
  ),
];
