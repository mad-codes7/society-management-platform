import 'package:flutter/material.dart';

import '../../core/models.dart';
import '../../design_system/panel.dart';
import '../../offline_queue/offline_queue_db.dart';

class ExpectedVisitorsView extends StatelessWidget {
  const ExpectedVisitorsView({
    super.key,
    required this.membership,
    required this.gate,
    required this.visitors,
    required this.queuedEvents,
    required this.onQueueEntry,
    required this.onQueueExit,
    this.policyFeedback,
  });

  final GuardMembership membership;
  final GateSummary gate;
  final List<ExpectedVisitor> visitors;
  final List<QueuedGateEvent> queuedEvents;
  final ValueChanged<ExpectedVisitor> onQueueEntry;
  final void Function(ExpectedVisitor visitor, String entryEventId) onQueueExit;
  final String? policyFeedback;

  String? _entryEventIdFor(String visitId) {
    for (final event in queuedEvents) {
      if (event.visitId == visitId && event.eventType == 'ENTRY') {
        return event.eventId;
      }
    }
    return null;
  }

  bool _hasExitFor(String visitId) {
    return queuedEvents.any(
      (event) => event.visitId == visitId && event.eventType == 'EXIT',
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        if (policyFeedback != null)
          Panel(
            'Gate policy notice',
            [Text(policyFeedback!)],
            tag: 'Rule check',
            tagTone: StatusTone.warning,
          ),
        Panel(
          'Expected visitors',
          [
            Text(
              '${membership.displaySocietyName} • ${gate.name} (${gate.code})',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            Text(
              visitors.isEmpty
                  ? 'Live visitor workflows and offline admission are unavailable.'
                  : 'Synthetic preview records until visitor APIs ship.',
            ),
            for (final visitor in visitors) ...[
              const Divider(),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      spacing: 4,
                      children: [
                        Text(
                          visitor.visitorName,
                          style: const TextStyle(fontWeight: FontWeight.bold),
                        ),
                        Text('${visitor.purpose} • ${visitor.unitLabel}'),
                        Text(
                          '${visitor.hostLabel} • ${visitor.windowLabel}',
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  StatusPill(
                    visitor.isPassExpired
                        ? 'Expired'
                        : visitor.isApproved
                        ? 'Approved'
                        : 'Pending host',
                    tone: visitor.isPassExpired
                        ? StatusTone.danger
                        : visitor.isApproved
                        ? StatusTone.success
                        : StatusTone.warning,
                  ),
                ],
              ),
              Builder(
                builder: (context) {
                  final entryEventId = _entryEventIdFor(visitor.visitId);
                  final hasExited = _hasExitFor(visitor.visitId);
                  return Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      FilledButton(
                        onPressed: entryEventId != null
                            ? null
                            : () => onQueueEntry(visitor),
                        child: Text(
                          entryEventId != null ? 'Entry queued' : 'Queue ENTRY',
                        ),
                      ),
                      if (entryEventId != null)
                        OutlinedButton(
                          onPressed: hasExited
                              ? null
                              : () => onQueueExit(visitor, entryEventId),
                          child: Text(hasExited ? 'Exit queued' : 'Queue EXIT'),
                        ),
                    ],
                  );
                },
              ),
            ],
          ],
          tag: visitors.isEmpty
              ? 'Visitor integration pending'
              : 'Preview / MB-03 pending',
          tagTone: StatusTone.warning,
        ),
      ],
    );
  }
}

class OfflineQueueView extends StatelessWidget {
  const OfflineQueueView({
    super.key,
    required this.membership,
    required this.gate,
    required this.queuedEvents,
    required this.guardUserId,
    required this.deviceId,
    required this.isPreview,
  });

  final GuardMembership membership;
  final GateSummary gate;
  final List<QueuedGateEvent> queuedEvents;
  final String guardUserId;
  final String? deviceId;
  final bool isPreview;

  @override
  Widget build(BuildContext context) {
    final pendingCount = queuedEvents
        .where((event) => event.status == QueueEventStatus.pending)
        .length;
    final scopeDevice = deviceId != null
        ? (deviceId!.length > 8 ? deviceId!.substring(0, 8) : deviceId!)
        : 'unenrolled';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        Panel(
          isPreview ? 'Preview offline queue' : 'Operational offline queue',
          [
            Text(
              'Scoped to Guard ${guardUserId.substring(0, 8)} • Device $scopeDevice • '
              '${membership.displaySocietyName} • ${gate.name} (${gate.code}).',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            Text(
              isPreview
                  ? 'Stored in isolated preview SQLite database; never exported to events:sync.'
                  : 'Stored in operational SQLite database; synced only when server enables offline admission.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            if (queuedEvents.isEmpty)
              Text(
                deviceId == null
                    ? 'Enroll this device on the Gate tab before viewing device-scoped records.'
                    : 'No queued gate events for this guard, device, society, and gate yet.',
              )
            else
              for (final event in queuedEvents) ...[
                const Divider(),
                Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        spacing: 3,
                        children: [
                          Text(
                            '#${event.deviceSeq} • ${event.eventType} (${event.source.dbValue})',
                            style: const TextStyle(fontWeight: FontWeight.bold),
                          ),
                          Text(
                            'Visit ${event.visitId.substring(0, 8)} • '
                            '${event.hasQrProof ? 'QR encrypted (AES-256-GCM)' : 'No QR proof'}',
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                          Text(
                            event.capturedAtUtc.toIso8601String(),
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                          if (event.lastErrorMessage != null)
                            Text(
                              event.lastErrorMessage!,
                              style: Theme.of(context).textTheme.bodySmall,
                            ),
                        ],
                      ),
                    ),
                    StatusPill(
                      event.status.dbValue,
                      tone: switch (event.status) {
                        QueueEventStatus.pending => StatusTone.warning,
                        QueueEventStatus.synced => StatusTone.success,
                        QueueEventStatus.rejected ||
                        QueueEventStatus.conflict => StatusTone.danger,
                      },
                    ),
                  ],
                ),
              ],
          ],
          tag: '$pendingCount pending',
          tagTone: pendingCount > 0 ? StatusTone.warning : StatusTone.neutral,
        ),
        const Panel('Replay, encryption & sign-out safety', [
          Text(
            'Pending QR evidence is encrypted with AES-256-GCM using an OS keystore key and cleared on acknowledgement (PR #19 contract). '
            'Preview events are isolated from operational sync batches. Signing out clears session tokens while preserving queued events under the original guard, device, society, and gate.',
          ),
        ], tag: 'AES-GCM + SQLite'),
      ],
    );
  }
}

class GuardAccountView extends StatelessWidget {
  const GuardAccountView({
    super.key,
    required this.guardUserId,
    required this.membership,
    required this.gate,
    required this.isPreview,
    required this.onSwitchSociety,
    required this.onChangeGate,
    required this.onSignOut,
    this.enrolledDevice,
    this.gateAuthorization,
  });

  final String guardUserId;
  final GuardMembership membership;
  final GateSummary? gate;
  final EnrolledDeviceInfo? enrolledDevice;
  final GateAuthorization? gateAuthorization;
  final bool isPreview;
  final VoidCallback onSwitchSociety;
  final VoidCallback onChangeGate;
  final VoidCallback onSignOut;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        Panel(
          'Guard identity & session',
          [
            SelectableText('Guard user ID: $guardUserId'),
            Text('Society: ${membership.displaySocietyName}'),
            if (membership.hasGrantsContext)
              Text(
                'Roles: ${membership.roles.isEmpty ? 'none' : membership.roles.join(', ')} • '
                'Gate grant: ${membership.canOperateGate ? 'visitor:gate:operate' : 'missing'}',
              ),
            Text(
              gate != null
                  ? 'Assigned gate: ${gate!.name} (${gate!.code})'
                  : 'Assigned gate: Not selected yet',
            ),
            if (!isPreview) ...[
              Text(
                enrolledDevice != null
                    ? 'Device ID: ${enrolledDevice!.deviceId}'
                    : 'Device ID: Not enrolled',
              ),
              Text(
                gateAuthorization != null
                    ? 'Gate auth: Verified (offline_admission_enabled: ${gateAuthorization!.offlineAdmissionEnabled})'
                    : 'Gate auth: Pending /authorize check',
              ),
            ],
            Text(
              isPreview
                  ? 'Session mode: Preview only (no backend credentials stored).'
                  : 'Session & device keys: Stored in OS secure storage; access token in memory only.',
            ),
          ],
          tag: isPreview ? 'Preview' : 'Active session',
          tagTone: isPreview ? StatusTone.warning : StatusTone.success,
        ),
        Panel('Duty controls', [
          OutlinedButton.icon(
            onPressed: onChangeGate,
            icon: const Icon(Icons.door_sliding_outlined),
            label: const Text('Change gate'),
          ),
          OutlinedButton.icon(
            onPressed: onSwitchSociety,
            icon: const Icon(Icons.swap_horiz),
            label: const Text('Switch society'),
          ),
          FilledButton.icon(
            onPressed: onSignOut,
            icon: const Icon(Icons.logout),
            label: Text(isPreview ? 'Exit preview' : 'Sign out'),
          ),
        ]),
      ],
    );
  }
}
