# Resident app

## Try the preview

With Flutter installed and an Android emulator or phone connected, run these
commands from `apps/resident_mobile`.

```sh
flutter pub get
flutter run
```

Choose **Explore preview**. You can draft a visitor invitation, respond to a
courier request, view sample bills and browse household records. Everything
resets when you leave the preview. No one receives a message or a gate pass.

## Sign in

For a [running backend](../../README.md) with HTTPS, replace the example
address with your server's address.

```sh
flutter run --dart-define=API_ORIGIN=https://api.example.org
```

Use a test account's email and password. The app lists your active societies.
The preview is hidden when you connect to a valid server.

## Check a change

Run `flutter analyze` and `flutter test` before opening a pull request.
