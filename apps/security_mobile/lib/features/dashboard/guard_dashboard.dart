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
            const Text(
              'Synthetic preview records until Phase 2 visitor APIs ship.',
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
                          child: Text(
                            hasExited ? 'Exit queued' : 'Queue EXIT',
                          ),
                        ),
                    ],
                  );
                },
              ),
            ],
          ],
          tag: 'Preview / MB-03 pending',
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
  });

  final GuardMembership membership;
  final GateSummary gate;
  final List<QueuedGateEvent> queuedEvents;

  @override
  Widget build(BuildContext context) {
    final pendingCount = queuedEvents
        .where((event) => event.status == QueueEventStatus.pending)
        .length;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        Panel(
          'Local offline queue',
          [
            Text(
              'Partitioned for ${membership.displaySocietyName} • ${gate.name} (${gate.code}).',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            if (queuedEvents.isEmpty)
              const Text(
                'No queued gate events for this gate yet. Synthetic entries saved locally appear here.',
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
                            '#${event.deviceSeq} • ${event.eventType}',
                            style: const TextStyle(fontWeight: FontWeight.bold),
                          ),
                          Text(
                            'Visit ${event.visitId.substring(0, 8)} • Guard ${event.guardUserId.substring(0, 8)}',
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
        const Panel(
          'Replay & sign-out safety',
          [
            Text(
              'Events stay saved in SQLite with monotonic device sequences and replay markers (PR #19 contract). Signing out clears session tokens while keeping pending events under the original guard identity.',
            ),
          ],
          tag: 'SQLite transactional',
        ),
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
        Panel(
          'Duty controls',
          [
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
          ],
        ),
      ],
    );
  }
}
