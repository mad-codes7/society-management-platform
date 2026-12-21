import 'package:flutter/material.dart';
import '../../design_system/panel.dart';

class Visitors extends StatefulWidget {
  const Visitors({
    required this.courierKey,
    super.key,
    required this.drafts,
    required this.onDraft,
    required this.decision,
    required this.onDecision,
  });
  final List<String> drafts;
  final GlobalKey courierKey;
  final ValueChanged<String> onDraft, onDecision;
  final String? decision;
  @override
  State<Visitors> createState() => _VisitorsState();
}

class _VisitorsState extends State<Visitors> {
  final form = GlobalKey<FormState>();
  final name = TextEditingController();
  String arrival = '6:30 PM';
  @override
  void dispose() {
    name.dispose();
    super.dispose();
  }

  String get draft =>
      '${name.text.trim().replaceAll(RegExp(r"\s+"), " ")} · Guest · $arrival';
  void save() {
    if (!form.currentState!.validate()) return;
    widget.onDraft(draft);
    name.clear();
    FocusScope.of(context).unfocus();
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Preview draft saved. No pass issued.')),
    );
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    spacing: 16,
    children: [
      Panel('Invite visitor', [
        const Text(
          'Use a fictional name. No QR pass or invitation will be sent.',
        ),
        Form(
          key: form,
          child: TextFormField(
            controller: name,
            maxLength: 80,
            decoration: const InputDecoration(labelText: 'Visitor name'),
            validator: (v) {
              if (v == null || v.trim().isEmpty) return 'Enter a visitor name.';
              if (widget.drafts.any(
                (d) => d.toLowerCase() == draft.toLowerCase(),
              )) {
                return 'This draft already exists.';
              }
              return null;
            },
          ),
        ),
        const Text('Guest · Main Gate · 22 Nov'),
        DropdownButtonFormField<String>(
          initialValue: arrival,
          decoration: const InputDecoration(labelText: 'Expected arrival'),
          items: [
            for (final t in ['6:30 PM', '7:00 PM', '7:30 PM'])
              DropdownMenuItem(value: t, child: Text(t)),
          ],
          onChanged: (v) => setState(() => arrival = v!),
        ),
        FilledButton(onPressed: save, child: const Text('Save preview draft')),
      ]),
      if (widget.drafts.isNotEmpty)
        Panel('Drafts', [for (final d in widget.drafts) Text(d)]),
      Panel(
        'Courier · Main Gate',
        [
          if (widget.decision == null) ...[
            const Text(
              'Simulate a walk-in decision. No guard will be notified.',
            ),
            Wrap(
              spacing: 12,
              runSpacing: 6,
              children: [
                FilledButton(
                  onPressed: () => widget.onDecision('Approved'),
                  child: const Text('Approve'),
                ),
                OutlinedButton(
                  onPressed: () => widget.onDecision('Rejected'),
                  child: const Text('Reject'),
                ),
              ],
            ),
          ] else
            const Text('Preview decision only. No gate access granted.'),
        ],
        key: widget.courierKey,
        tag: widget.decision ?? 'Awaiting approval',
      ),
      const Panel('Expected visitors', [
        Text('Rohan Mehta · Guest · 6:30 PM'),
      ], tag: 'Pre-approved'),
    ],
  );
}
