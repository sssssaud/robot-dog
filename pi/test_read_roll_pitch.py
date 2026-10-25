"""Does read_roll_pitch drop a corrupted quaternion? Fake IMU, no hardware."""
import main as dog

GOOD = (+0.99994, -0.00537, +0.01068, 0.0)   # roll -0.615, pitch +1.224
# w\x27s sign bit flipped on the bus; x/y/z keep their true signs, so this is NOT
# the antipode and it mirrors roll and pitch.
CORRUPT = (-1.00006, -0.00537, +0.01068, 0.0)


class FakeBNO:
    def __init__(self, seq):
        self.seq = list(seq)

    @property
    def quaternion(self):
        return self.seq.pop(0)


def read(seq):
    dog.bno = FakeBNO(seq)
    dog.imu_ready = True
    return dog.read_roll_pitch()


def close(got, want, tol=0.01):
    return got is not None and abs(got[0] - want[0]) < tol and abs(got[1] - want[1]) < tol


TRUTH = read([GOOD] * 3)
print(f"three good reads      -> roll {TRUTH[0]:+.3f} pitch {TRUTH[1]:+.3f}")
assert close(TRUTH, (-0.615, +1.224), tol=0.01), TRUTH

for name, seq in (
    ("corrupt in the middle", [GOOD, CORRUPT, GOOD]),
    ("corrupt first        ", [CORRUPT, GOOD, GOOD]),
    ("corrupt last         ", [GOOD, GOOD, CORRUPT]),
):
    got = read(seq)
    print(f"{name} -> roll {got[0]:+.3f} pitch {got[1]:+.3f}")
    assert close(got, TRUTH), f"{name}: {got} != {TRUTH}"

# Unfiltered, that same corrupt read mirrors the answer - this is what we are buying.
mirrored = read([CORRUPT] * 3)
print(f"all three corrupt     -> roll {mirrored[0]:+.3f} pitch {mirrored[1]:+.3f}  (mirrored, as expected)")
assert mirrored[0] * TRUTH[0] < 0, "corrupt read should mirror roll"

assert read([None] * 3) is None, "all-None reads must return None"
dog.imu_ready = False
assert dog.read_roll_pitch() is None, "no IMU must return None"

print("\nOK - a single corrupted read no longer reaches the balance loop.")
