import 'package:flutter/material.dart';
import 'theme.dart';

enum StatusTone { neutral, success, warning, danger }

class StatusPill extends StatelessWidget {
  const StatusPill(this.label, {super.key, this.tone = StatusTone.neutral});

  final String label;
  final StatusTone tone;

  @override
  Widget build(BuildContext context) {
    final (bg, fg) = switch (tone) {
      StatusTone.neutral => (cloud, navy),
      StatusTone.success => (mint, navy),
      StatusTone.warning => (amberSurface, amberInk),
      StatusTone.danger => (coralSurface, coralInk),
    };
    return DecoratedBox(
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: line),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w600,
            color: fg,
          ),
        ),
      ),
    );
  }
}

class Panel extends StatelessWidget {
  const Panel(
    this.title,
    this.content, {
    super.key,
    this.tag,
    this.tagTone = StatusTone.success,
  });

  final String title;
  final String? tag;
  final StatusTone tagTone;
  final List<Widget> content;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: line),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8,
            runSpacing: 6,
            children: [
              Text(
                title,
                style: Theme.of(
                  context,
                ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
              ),
              if (tag != null) StatusPill(tag!, tone: tagTone),
            ],
          ),
          ...content,
        ],
      ),
    );
  }
}

class ConnectivityBanner extends StatelessWidget {
  const ConnectivityBanner({
    super.key,
    required this.isOffline,
    required this.pendingCount,
    this.onRetry,
  });

  final bool isOffline;
  final int pendingCount;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final bg = isOffline ? amberSurface : mint;
    final fg = isOffline ? amberInk : navy;
    final icon = isOffline ? Icons.wifi_off_rounded : Icons.cloud_done_outlined;
    final text = isOffline
        ? 'Offline mode • Gate events saved locally ($pendingCount pending sync)'
        : pendingCount > 0
        ? 'Connected • $pendingCount event(s) awaiting Phase 2 sync API'
        : 'Connected • Guard session active';

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: line),
      ),
      child: Row(
        children: [
          Icon(icon, size: 18, color: fg),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              text,
              style: TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w600,
                color: fg,
              ),
            ),
          ),
          if (onRetry != null)
            TextButton(onPressed: onRetry, child: const Text('Check')),
        ],
      ),
    );
  }
}
