from dance_crm.security import hash_password, verify_password


def test_verify_correct_password() -> None:
    stored = hash_password("s3cret-pass")

    assert verify_password("s3cret-pass", stored) is True


def test_verify_wrong_password() -> None:
    stored = hash_password("s3cret")

    assert verify_password("another", stored) is False


def test_hash_does_not_contain_password() -> None:
    stored = hash_password("s3cret")

    assert "s3cret" not in stored


def test_same_password_gives_different_hashes() -> None:
    first = hash_password("s3cret")
    second = hash_password("s3cret")

    assert first != second


def test_hash_has_expected_format() -> None:
    stored = hash_password("s3cret")
    algorithm, params, salt, key = stored.split("$")

    assert algorithm == "scrypt"
    assert "N=" in params and "r=" in params and "p=" in params
    assert salt and key


def test_verify_rejects_garbage_stored_string() -> None:
    assert verify_password("s3cret", "not-a-hash") is False
    assert verify_password("s3cret", "") is False
