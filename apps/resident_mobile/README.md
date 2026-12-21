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

Start the [backend](../../README.md) on your computer. For an Android
emulator, use the following command with a synthetic test account.

```sh
flutter run --dart-define=API_ORIGIN=http://10.0.2.2:8000/api/v1
```

For a USB device, run `adb reverse tcp:8000 tcp:8000` and use
`http://localhost:8000/api/v1` instead. HTTP is available only for local
debugging. For a hosted server, use HTTPS.

```sh
flutter run --dart-define=API_ORIGIN=https://api.example.org
```

Sign in with email and password, then choose your society. **Household** shows
your profile, family and emergency contacts. **Vehicles** lists registrations.
**History** shows occupancy, ownership and leases. These records are read-only.

Use **Switch society** on Home to change societies. The local demo names
Amber Lantern and Indigo Kite come from the demo setup. Other societies
show their ID until the API provides names.

## Check a change

Run `flutter analyze` and `flutter test` before opening a pull request.
