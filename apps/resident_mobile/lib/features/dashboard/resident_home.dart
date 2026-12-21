import 'package:flutter/material.dart';
import '../../core/auth_api.dart';
import '../../design_system/panel.dart';

class ResidentHome extends StatelessWidget {
  const ResidentHome({
    super.key,
    required this.home,
    required this.onSwitch,
    required this.onReload,
  });
  final SocietyHome home;
  final VoidCallback onSwitch, onReload;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    spacing: 14,
    children: [
      Panel('Current society', [
        SelectableText(home.membership.society),
        OutlinedButton.icon(
          onPressed: onSwitch,
          icon: const Icon(Icons.swap_horiz),
          label: const Text('Switch society'),
        ),
      ]),
      if (home.records.isEmpty)
        const Text(
          'No active resident profile is linked to this account in this society. Contact your administrator.',
        ),
      for (final record in home.records)
        Panel(record.name, [
          Text('Unit ID: ${record.unit}'),
          if (record.primary) const Text('Primary contact'),
        ], tag: record.type),
      TextButton.icon(
        onPressed: onReload,
        icon: const Icon(Icons.refresh),
        label: const Text('Refresh profile'),
      ),
    ],
  );
}
