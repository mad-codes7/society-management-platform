import 'package:flutter/material.dart';

import '../../core/models.dart';
import '../../design_system/panel.dart';

class GateSelectionView extends StatelessWidget {
  const GateSelectionView({
    super.key,
    required this.membership,
    required this.gates,
    required this.isPreview,
    required this.onSelectGate,
    required this.onSwitchSociety,
    this.selectedGate,
    this.enrolledDevice,
    this.gateAuthorization,
    this.pairingKeyController,
    this.onEnrollDevice,
    this.onAuthorizeGate,
    this.onClearDeviceKey,
    this.deviceStatusMessage,
    this.boundaryStatus,
    this.onCheckBoundary,
  });

  final GuardMembership membership;
  final List<GateSummary> gates;
  final bool isPreview;
  final GateSummary? selectedGate;
  final EnrolledDeviceInfo? enrolledDevice;
  final GateAuthorization? gateAuthorization;
  final TextEditingController? pairingKeyController;
  final ValueChanged<GateSummary> onSelectGate;
  final VoidCallback onSwitchSociety;
  final VoidCallback? onEnrollDevice;
  final VoidCallback? onAuthorizeGate;
  final VoidCallback? onClearDeviceKey;
  final String? deviceStatusMessage;
  final String? boundaryStatus;
  final VoidCallback? onCheckBoundary;

  @override
  Widget build(BuildContext context) {
    final usesPreviewGates =
        isPreview || (gates.isNotEmpty && gates.first.isPreviewMock);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        Panel(
          membership.displaySocietyName,
          [
            SelectableText('Society ID: ${membership.societyId}'),
            if (selectedGate != null)
              Text(
                'Active duty gate: ${selectedGate!.name} (${selectedGate!.code})',
              ),
            OutlinedButton.icon(
              onPressed: onSwitchSociety,
              icon: const Icon(Icons.swap_horiz),
              label: const Text('Switch society'),
            ),
          ],
          tag: 'Active scope',
        ),
        Panel(
          'Select duty gate',
          [
            Text(
              usesPreviewGates
                  ? 'Provisional gate list until Phase 2 gate assignment APIs ship.'
                  : 'Effective gate assignments loaded from /guard-assignments/me.',
            ),
            if (gates.isEmpty)
              const Text(
                'No active gate assignments found for your membership in this society.',
              )
            else
              for (final gate in gates)
                if (selectedGate?.gateId == gate.gateId)
                  FilledButton.icon(
                    onPressed: () => onSelectGate(gate),
                    icon: const Icon(Icons.check_circle_outline),
                    label: Text('${gate.name} (${gate.code}) • Active'),
                  )
                else
                  OutlinedButton.icon(
                    onPressed: () => onSelectGate(gate),
                    icon: const Icon(Icons.sensor_door_outlined),
                    label: Text('${gate.name} (${gate.code})'),
                  ),
          ],
          tag: usesPreviewGates ? 'Preview / MB-03 pending' : 'PR #20 live',
          tagTone: usesPreviewGates ? StatusTone.warning : StatusTone.success,
        ),
        if (!isPreview && selectedGate != null)
          Panel(
            'Device pairing & authorization',
            [
              if (enrolledDevice == null) ...[
                const Text(
                  'Enter the 10-minute pairing key issued by your society administrator. Keys are stored only in OS secure storage.',
                ),
                if (pairingKeyController != null)
                  TextField(
                    controller: pairingKeyController,
                    obscureText: true,
                    autocorrect: false,
                    enableSuggestions: false,
                    decoration: const InputDecoration(
                      labelText: 'Pairing key (X-Guard-Device-Key)',
                    ),
                  ),
                FilledButton.icon(
                  onPressed: onEnrollDevice,
                  icon: const Icon(Icons.phonelink_lock_outlined),
                  label: const Text('Pair & enroll device'),
                ),
              ] else ...[
                SelectableText('Enrolled device ID: ${enrolledDevice!.deviceId}'),
                Text(
                  'Credential expires: ${enrolledDevice!.expiresAt.toUtc().toIso8601String()}',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                if (gateAuthorization != null)
                  Text(
                    'Authorized at gate • offline_admission_enabled: ${gateAuthorization!.offlineAdmissionEnabled}',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                FilledButton.icon(
                  onPressed: onAuthorizeGate,
                  icon: const Icon(Icons.verified_outlined),
                  label: const Text('Authorize at gate'),
                ),
                OutlinedButton.icon(
                  onPressed: onClearDeviceKey,
                  icon: const Icon(Icons.delete_outline),
                  label: const Text('Clear local device key'),
                ),
              ],
              if (deviceStatusMessage != null)
                Text(
                  deviceStatusMessage!,
                  style: Theme.of(context).textTheme.bodySmall,
                ),
            ],
            tag: gateAuthorization != null
                ? 'Gate authorized'
                : enrolledDevice != null
                ? 'Device paired'
                : 'Pairing required',
            tagTone: gateAuthorization != null
                ? StatusTone.success
                : StatusTone.warning,
          ),
        Panel(
          'Guard offline policy',
          [
            const Text(
              '• Queue only ENTRY and EXIT for approved, unexpired passes.\n'
              '• Respect server offline_admission_enabled policy.\n'
              '• Never store device keys in SQLite or logs.\n'
              '• Pending events stay linked to your guard ID across sign-out.',
            ),
            if (onCheckBoundary != null)
              OutlinedButton.icon(
                onPressed: onCheckBoundary,
                icon: const Icon(Icons.verified_user_outlined),
                label: const Text('Verify guard role boundary'),
              ),
            if (boundaryStatus != null)
              Text(
                boundaryStatus!,
                style: Theme.of(context).textTheme.bodySmall,
              ),
          ],
          tag: 'Policy active',
        ),
      ],
    );
  }
}
