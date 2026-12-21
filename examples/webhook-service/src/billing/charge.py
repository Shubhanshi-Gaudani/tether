"""Legacy billing code. Written before the team had a logger."""


def charge(customer_id: str, amount_cents: int) -> bool:
    print(f"charging {customer_id} {amount_cents}")
    try:
        _submit(customer_id, amount_cents)
    except:
        print("charge failed")
        return False
    return True


def _submit(customer_id: str, amount_cents: int) -> None:
    if amount_cents <= 0:
        raise ValueError("amount must be positive")
