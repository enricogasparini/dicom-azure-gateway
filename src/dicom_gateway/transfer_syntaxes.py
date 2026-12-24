"""The encodings in which the gateway takes instances from a sender and gives them to a destination.

Azure stores only encodings with explicit value representations. Implicit VR
Little Endian is missing here, because a conversion has to guess some of the
representations, such as those of private attributes. A guess can change the
meaning of a value.
"""

from __future__ import annotations

from pydicom.uid import (
    JPEG2000,
    DeflatedExplicitVRLittleEndian,
    ExplicitVRBigEndian,
    ExplicitVRLittleEndian,
    ImplicitVRLittleEndian,
    JPEG2000Lossless,
    JPEGBaseline8Bit,
    JPEGLossless,
    JPEGLosslessSV1,
    RLELossless,
)

# The compressed encodings that Azure names in its conformance statement.
_COMPRESSED = (
    JPEG2000Lossless,
    JPEGLosslessSV1,
    RLELossless,
    JPEG2000,
    JPEGBaseline8Bit,
    JPEGLossless,
)

# What a sender can use. If it offers more than one of these for the same
# presentation context, pynetdicom picks the first in this order.
STORE_SYNTAXES = (
    ExplicitVRLittleEndian,
    DeflatedExplicitVRLittleEndian,
    ExplicitVRBigEndian,
    *_COMPRESSED,
)

# A destination picks one of these for each storage class. pynetdicom converts
# between them if it has to.
CONVERTIBLE_SYNTAXES = (
    ExplicitVRLittleEndian,
    ImplicitVRLittleEndian,
    DeflatedExplicitVRLittleEndian,
)

# A destination can also accept each of these by itself, and pynetdicom then uses
# the one that an instance has. Compressed and big-endian instances have no other
# way through. For explicit VR, it avoids a conversion to implicit VR, which loses
# the representations of private attributes.
EXACT_SYNTAXES = (
    ExplicitVRLittleEndian,
    *_COMPRESSED,
    ExplicitVRBigEndian,
    DeflatedExplicitVRLittleEndian,
)
