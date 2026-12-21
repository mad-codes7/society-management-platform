import 'package:flutter/material.dart';
import '../../design_system/panel.dart';
import '../../design_system/theme.dart';
import 'visitors.dart';

// All state is local to this route. It has no API or session dependency.
class ResidentPreview extends StatefulWidget {
  const ResidentPreview({super.key});
  @override
  State<ResidentPreview> createState() => _ResidentPreviewState();
}

class _ResidentPreviewState extends State<ResidentPreview> {
  static const tabs = ['Home', 'Visitors', 'Payments', 'Services', 'More'];
  static const icons = [
    Icons.home_outlined,
    Icons.badge_outlined,
    Icons.receipt_long_outlined,
    Icons.grid_view_outlined,
    Icons.more_horiz,
  ];
  static const titles = [
    'Good evening, Ananya',
    'Visitors',
    'Maintenance',
    'Amenities',
    'My household',
    'Helpdesk',
  ];
  static const descriptions = [
    'Silver Oak Residency · Tower A · 804',
    'Manage invitations and gate requests',
    'Invoices, receipts and payment history',
    'Find an available time for your family',
    'Profile, documents and community',
    'Track issues and request assistance',
  ];
  int page = 0;
  final drafts = <String>[];
  final courier = GlobalKey();
  void reviewCourier() {
    go(1);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final target = courier.currentContext;
      if (target != null) {
        Scrollable.ensureVisible(target, alignment: 0.25);
      }
    });
  }

  String? decision;
  String? slot;
  void go(int index) => setState(() => page = index);

  @override
  Widget build(BuildContext context) {
    final type = Theme.of(context).textTheme;
    return PopScope(
      canPop: page == 0,
      onPopInvokedWithResult: (popped, _) {
        if (!popped) go(0);
      },
      child: Scaffold(
        appBar: AppBar(
          leading: BackButton(
            onPressed: () => page == 0 ? Navigator.pop(context) : go(0),
          ),
          title: const Text(
            'Preview • Sample data',
            style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
          ),
        ),
        bottomNavigationBar: NavigationBar(
          selectedIndex: page == 5 ? 3 : page,
          onDestinationSelected: go,
          labelBehavior:
              MediaQuery.sizeOf(context).width < 360 ||
                  MediaQuery.textScalerOf(context).scale(14) > 17
              ? NavigationDestinationLabelBehavior.onlyShowSelected
              : NavigationDestinationLabelBehavior.alwaysShow,
          destinations: [
            for (int i = 0; i < tabs.length; i++)
              NavigationDestination(icon: Icon(icons[i]), label: tabs[i]),
          ],
        ),
        body: SafeArea(
          child: Align(
            alignment: Alignment.topCenter,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 650),
              child: SingleChildScrollView(
                key: ValueKey(page),
                padding: const EdgeInsets.fromLTRB(20, 6, 20, 28),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 16,
                  children: [
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      spacing: 6,
                      children: [
                        Text(
                          titles[page],
                          style: type.headlineSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                            color: navy,
                          ),
                        ),
                        Text(descriptions[page], style: type.bodyMedium),
                      ],
                    ),
                    if (page == 0 || page == 2)
                      Panel('Maintenance due', [
                        Text(
                          '₹6,840',
                          style: type.headlineMedium?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        const Text('Invoice NOV-2026 / A-804'),
                        if (page == 0)
                          FilledButton(
                            onPressed: () => go(2),
                            child: const Text('View invoice'),
                          )
                        else
                          const Text('Payments are unavailable in preview.'),
                      ], tag: 'Due 30 Nov'),
                    if (page == 0) ...[
                      Panel('Quick actions', [
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [
                            action(Icons.person_add_alt, 'Invite visitor', 1),
                            action(Icons.event_available, 'Book facility', 3),
                            action(Icons.support_agent, 'Complaint', 5),
                          ],
                        ),
                      ]),
                      Panel('Arriving today', [
                        const Text('Rohan Mehta · Guest · 6:30 PM'),
                        TextButton(
                          onPressed: reviewCourier,
                          child: Text(
                            decision == null
                                ? 'Review courier request'
                                : 'Courier · $decision',
                          ),
                        ),
                      ], tag: 'Pre-approved'),
                      const Panel('Society updates', [
                        Text('Water supply maintenance · 24 Nov'),
                      ]),
                      const Text(
                        'No connected society. Changes reset when you leave preview.',
                      ),
                    ],
                    if (page == 1)
                      Visitors(
                        courierKey: courier,
                        drafts: drafts,
                        decision: decision,
                        onDraft: (value) => setState(() => drafts.add(value)),
                        onDecision: (value) => setState(() => decision = value),
                      ),
                    if (page == 2)
                      const Panel('Previous payments', [
                        Text('October 2026 · ₹6,840 · Paid'),
                        Divider(),
                        Text('September 2026 · ₹6,840 · Paid'),
                      ]),
                    if (page == 3) ...[
                      Panel('Clubhouse', [
                        const Text('Saturday, 28 November'),
                        Wrap(
                          spacing: 8,
                          children: [
                            for (final time in ['10:00–12:00', '14:00–16:00'])
                              ChoiceChip(
                                label: Text(time),
                                selected: slot == time,
                                onSelected: (yes) =>
                                    setState(() => slot = yes ? time : null),
                              ),
                          ],
                        ),
                        if (slot != null)
                          Text('Selected $slot. No booking made.'),
                      ], tag: 'Capacity 40'),
                      const Panel('Booking history', [
                        Text('Badminton court · 26 Nov · Confirmed'),
                      ]),
                      action(Icons.support_agent, 'Helpdesk', 5),
                    ],
                    if (page == 4) ...[
                      const Panel('Tower A · Flat 804', [
                        Text('Ananya Deshmukh · Owner'),
                        Divider(),
                        Text('Family members · 3'),
                        Text('Vehicles · 2'),
                        Text('Emergency contacts · 2'),
                      ]),
                      const Panel('Society records', [
                        Text('Share certificate · Restricted access'),
                        Text('Meeting agenda · 30 Nov'),
                        Text('Poll · Gym operating hours'),
                        Text('Bylaws · Updated 2026'),
                      ]),
                      action(Icons.support_agent, 'Helpdesk', 5),
                    ],
                    if (page == 5) ...[
                      const Panel('Water leakage · CMP-2048', [
                        Text('22 Nov · Reported'),
                        Text('23 Nov · Assigned to maintenance'),
                        Text('Resolution awaiting resident confirmation'),
                      ], tag: 'In progress'),
                      const Panel('Need help?', [
                        Text(
                          'New complaints and photo uploads are unavailable in preview.',
                        ),
                      ]),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget action(IconData icon, String label, int destination) =>
      TextButton.icon(
        style: TextButton.styleFrom(
          backgroundColor: mint,
          foregroundColor: navy,
          minimumSize: const Size(48, 48),
        ),
        onPressed: () => go(destination),
        icon: Icon(icon, size: 18),
        label: Text(label),
      );
}
