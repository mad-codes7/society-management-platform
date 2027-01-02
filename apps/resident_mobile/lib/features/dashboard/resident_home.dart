import 'package:flutter/material.dart';
import '../../core/auth_api.dart';
import '../../design_system/panel.dart';
import '../../design_system/theme.dart';

class ResidentHome extends StatefulWidget {
  const ResidentHome({
    super.key,
    required this.home,
    required this.label,
    required this.onSwitch,
    required this.onReload,
    required this.onLogout,
  });
  final SocietyHome home;
  final String label;
  final VoidCallback onSwitch, onReload, onLogout;
  @override
  State<ResidentHome> createState() => _ResidentHomeState();
}

class _ResidentHomeState extends State<ResidentHome> {
  int page = 0;
  static const tabs = ['Home', 'Household', 'Vehicles', 'History'];
  static const icons = [
    Icons.home_outlined,
    Icons.people_outline,
    Icons.directions_car_outlined,
    Icons.history,
  ];
  SocietyHome get home => widget.home;

  Widget section(Section key) {
    final rows = home.items[key] ?? [];
    return Panel(key.title, [
      if (home.errors[key] case final message?)
        Text(message)
      else if (rows.isEmpty)
        const Text('No records found.')
      else
        for (final (index, item) in rows.indexed) ...[
          if (index > 0) const Divider(),
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            spacing: 8,
            children: [
              Text(
                item.title,
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
              if (item.tag != null)
                Text(
                  item.tag!,
                  style: const TextStyle(
                    color: teal,
                    fontWeight: FontWeight.w600,
                  ),
                ),
            ],
          ),
          if (item.detail.isNotEmpty) SelectableText(item.detail),
        ],
    ]);
  }

  Widget shortcut(int index, Section key) {
    final count = home.items[key]?.length;
    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: Icon(icons[index], color: teal),
      title: Text(tabs[index]),
      subtitle: Text(
        count == null ? 'Records unavailable' : '${key.title} · $count',
      ),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => setState(() => page = index),
    );
  }

  @override
  Widget build(BuildContext context) {
    final type = Theme.of(context).textTheme;
    final hasHome = home.records.isNotEmpty;
    final hasPersonalRecords =
        hasHome ||
        home.items.values.any((items) => items.isNotEmpty) ||
        home.errors.isNotEmpty;
    return PopScope(
      canPop: page == 0,
      onPopInvokedWithResult: (popped, _) {
        if (!popped) setState(() => page = 0);
      },
      child: Scaffold(
        appBar: AppBar(
          title: Text(
            widget.label,
            style: type.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          leading: const Icon(Icons.apartment_rounded, color: teal),
          actions: [
            IconButton(
              tooltip: 'Sign out',
              onPressed: widget.onLogout,
              icon: const Icon(Icons.logout),
            ),
          ],
        ),
        bottomNavigationBar: hasPersonalRecords
            ? NavigationBar(
                selectedIndex: page,
                onDestinationSelected: (i) => setState(() => page = i),
                labelBehavior:
                    MediaQuery.sizeOf(context).width < 360 ||
                        MediaQuery.textScalerOf(context).scale(14) > 17
                    ? NavigationDestinationLabelBehavior.onlyShowSelected
                    : NavigationDestinationLabelBehavior.alwaysShow,
                destinations: [
                  for (final (i, title) in tabs.indexed)
                    NavigationDestination(icon: Icon(icons[i]), label: title),
                ],
              )
            : null,
        body: SafeArea(
          child: Align(
            alignment: Alignment.topCenter,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 640),
              child: SingleChildScrollView(
                key: ValueKey(page),
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 28),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 16,
                  children: [
                    if (page == 0) ...[
                      Text(
                        hasHome
                            ? 'Welcome, ${home.records.first.name}'
                            : 'Welcome home',
                        style: type.headlineSmall?.copyWith(
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      if (!hasHome)
                        const Panel('No linked home', [
                          Text(
                            'Ask your society administrator to link an active resident profile to this account.',
                          ),
                        ]),
                      for (final record in home.records)
                        Container(
                          padding: const EdgeInsets.all(20),
                          decoration: BoxDecoration(
                            color: navy,
                            borderRadius: BorderRadius.circular(20),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            spacing: 10,
                            children: [
                              Text(
                                home.unitLabel(record.unit),
                                style: type.headlineSmall?.copyWith(
                                  color: Colors.white,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              Text(
                                [
                                  record.type,
                                  if (record.primary) 'Primary contact',
                                ].join(' · '),
                                style: const TextStyle(color: mint),
                              ),
                            ],
                          ),
                        ),
                      if (hasPersonalRecords)
                        Panel('My records', [
                          shortcut(1, Section.family),
                          shortcut(2, Section.vehicles),
                          shortcut(3, Section.occupancies),
                        ]),
                      OutlinedButton.icon(
                        onPressed: widget.onSwitch,
                        icon: const Icon(Icons.swap_horiz),
                        label: const Text('Switch society'),
                      ),
                    ] else ...[
                      Text(
                        tabs[page],
                        style: type.headlineSmall?.copyWith(
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      if (page == 1) ...[
                        for (final r in home.records)
                          Panel(r.name, [
                            Text(home.unitLabel(r.unit)),
                            if (r.email != null) SelectableText(r.email!),
                            if (r.mobile != null) SelectableText(r.mobile!),
                          ], tag: r.type),
                        section(Section.family),
                        section(Section.contacts),
                      ],
                      if (page == 2) section(Section.vehicles),
                      if (page == 3) ...[
                        section(Section.occupancies),
                        section(Section.ownerships),
                        section(Section.leases),
                      ],
                    ],
                    TextButton.icon(
                      onPressed: widget.onReload,
                      icon: const Icon(Icons.refresh),
                      label: const Text('Refresh profile'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
