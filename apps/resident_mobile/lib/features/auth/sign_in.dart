import 'package:flutter/material.dart';
import '../../core/auth_api.dart';

class SignIn extends StatefulWidget {
  final AuthApi? api;
  const SignIn({super.key, this.api});
  @override
  State<SignIn> createState() => _SignInState();
}

class _SignInState extends State<SignIn> {
  final email = TextEditingController(), password = TextEditingController();
  final form = GlobalKey<FormState>();
  bool busy = false;
  String? error;
  List<Membership>? memberships;
  @override
  void dispose() {
    email.dispose();
    password.dispose();
    super.dispose();
  }

  Future<void> submit() async {
    if (busy) return;
    final leaving = memberships != null;
    if (!leaving && !form.currentState!.validate()) return;
    setState(() {
      busy = true;
      error = null;
      memberships = null;
    });
    try {
      if (leaving) {
        await widget.api!.logout();
      } else {
        final rows = await widget.api!.login(email.text, password.text);
        if (mounted) {
          memberships = rows;
          email.clear();
        }
      }
    } on AuthFailure catch (e) {
      error = leaving
          ? 'Local session cleared. Server sign-out could not be confirmed.'
          : e.message;
    } catch (_) {
      error =
          'Secure storage unavailable. Session change could not be confirmed.';
    } finally {
      if (mounted) {
        password.clear();
        setState(() => busy = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final preview = widget.api == null;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    Icons.apartment_rounded,
                    size: 52,
                    color: theme.colorScheme.primary,
                  ),
                  const SizedBox(height: 16),
                  Text('Resident portal', style: theme.textTheme.labelLarge),
                  const SizedBox(height: 8),
                  Text(
                    memberships == null ? 'Welcome home' : 'Your societies',
                    style: theme.textTheme.headlineLarge,
                  ),
                  const SizedBox(height: 24),
                  if (busy)
                    const LinearProgressIndicator(
                      semanticsLabel: 'Contacting your society',
                    )
                  else if (memberships case final rows?) ...[
                    if (rows.isEmpty)
                      const Text(
                        'No active society memberships. Contact your administrator.',
                      ),
                    for (final row in rows)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        leading: const Icon(Icons.home_outlined),
                        title: Text(row.society),
                      ),
                    const SizedBox(height: 20),
                    FilledButton(
                      onPressed: submit,
                      child: const Text('Sign out'),
                    ),
                  ] else ...[
                    if (preview)
                      const Padding(
                        padding: EdgeInsets.only(bottom: 16),
                        child: Text(
                          'Preview only • Sign-in is disabled until an HTTPS server is configured.',
                        ),
                      ),
                    Form(
                      key: form,
                      child: Column(
                        children: [
                          TextFormField(
                            controller: email,
                            enabled: !preview,
                            keyboardType: TextInputType.emailAddress,
                            autocorrect: false,
                            textInputAction: TextInputAction.next,
                            decoration: const InputDecoration(
                              labelText: 'Email address',
                            ),
                            validator: (v) =>
                                RegExp(
                                      r'^[^@\s]+@[^@\s]+\.[^@\s]+$',
                                    ).hasMatch(v!.trim()) &&
                                    v.trim().length <= 150
                                ? null
                                : 'Enter a valid email address.',
                          ),
                          const SizedBox(height: 16),
                          TextFormField(
                            controller: password,
                            enabled: !preview,
                            obscureText: true,
                            autocorrect: false,
                            enableSuggestions: false,
                            onFieldSubmitted: (_) => submit(),
                            decoration: const InputDecoration(
                              labelText: 'Password',
                            ),
                            validator: (v) => v!.isEmpty || v.length > 1024
                                ? 'Enter your password.'
                                : null,
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 20),
                    if (error != null)
                      Semantics(
                        liveRegion: true,
                        child: Padding(
                          padding: const EdgeInsets.only(bottom: 16),
                          child: Text(
                            error!,
                            style: TextStyle(color: theme.colorScheme.error),
                          ),
                        ),
                      ),
                    FilledButton(
                      onPressed: preview
                          ? () => Navigator.pushNamed(context, '/preview')
                          : submit,
                      child: Text(preview ? 'Explore preview' : 'Sign in'),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
