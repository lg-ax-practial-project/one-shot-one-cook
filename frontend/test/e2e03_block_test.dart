import 'package:flutter_test/flutter_test.dart';

// Deliberately failing test: checks that a red PR cannot be merged (E2E-03). Close the PR after the check.
void main() {
  test('E2E-03 merge block check', () => expect(1, 2));
}
