import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/validators.dart';
import '../../l10n/app_localizations.dart';
import '../../services/api_exceptions.dart';
import '../../state/session_controller.dart';
import 'auth_widgets.dart';
import 'reset_screen.dart';
import 'sign_up_screen.dart';

/// One field (username or phone) + password, then straight into the app.
class SignInScreen extends StatefulWidget {
  const SignInScreen({super.key});

  @override
  State<SignInScreen> createState() => _SignInScreenState();
}

class _SignInScreenState extends State<SignInScreen> {
  final _form = GlobalKey<FormState>();
  final _identifier = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _identifier.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    final raw = _identifier.text.trim();
    // A phone number goes to the backend as E.164; usernames are sent as typed.
    final identifier = looksLikePhone(raw) ? normalizePhone(raw) : raw;
    setState(() {
      _busy = true;
      _error = null;
    });
    final session = context.read<SessionController>();
    try {
      await session.signIn(identifier, _password.text);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = switch (e.kind) {
          ApiErrorKind.network => 'network',
          ApiErrorKind.unauthorized ||
          ApiErrorKind.forbidden ||
          ApiErrorKind.notFound ||
          ApiErrorKind.conflict =>
            'invalid',
          _ => 'generic',
        };
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    return AuthScaffold(
      showTools: true,
      child: AuthCard(
        child: Form(
          key: _form,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextFormField(
                key: const Key('identifier'),
                controller: _identifier,
                autofillHints: const [AutofillHints.username],
                textInputAction: TextInputAction.next,
                autocorrect: false,
                decoration: InputDecoration(
                  labelText: l10n.usernameOrPhone,
                  prefixIcon: const Icon(Icons.person_outline_rounded),
                ),
                validator: (v) => (v == null || v.trim().isEmpty) ? l10n.validationRequired : null,
              ),
              const SizedBox(height: 14),
              PasswordField(
                key: const Key('password'),
                controller: _password,
                label: l10n.password,
                autofillHints: const [AutofillHints.password],
                textInputAction: TextInputAction.done,
                onSubmitted: (_) => _submit(),
                validator: (v) => (v == null || v.isEmpty) ? l10n.validationRequired : null,
              ),
              const SizedBox(height: 10),
              if (_error != null) InlineError(authErrorText(l10n, _error!)),
              BusyButton(label: l10n.signIn, busy: _busy, onPressed: _submit),
              Align(
                alignment: Alignment.centerRight,
                child: TextButton(
                  onPressed: () => Navigator.of(context)
                      .push(MaterialPageRoute<void>(builder: (_) => const ResetScreen())),
                  child: Text(l10n.forgotPassword),
                ),
              ),
              const Divider(height: 24),
              OutlinedButton(
                onPressed: () => Navigator.of(context)
                    .push(MaterialPageRoute<void>(builder: (_) => const SignUpScreen())),
                child: Text(l10n.noAccount),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
