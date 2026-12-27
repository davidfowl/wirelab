    // Caller has bounded the input to 1..8 bytes and owns the size policy.
    private static int Packed(ReadOnlySpan<byte> s)
    {
        if (s.Length < 4)
        {
            int n = PackedDigit(s[0]);
            if (s.Length == 1) return n;
            n = 10 * n + PackedDigit(s[1]);
            return s.Length == 2 ? n : 10 * n + PackedDigit(s[2]);
        }

        // XOR with ASCII '0' maps exactly '0'..'9' to 0..9. Keep the last
        // four digits in the high word, first digit in its low byte.
        const uint zeroes = 0x30303030;
        ulong digits = (ulong)(BinaryPrimitives.ReadUInt32LittleEndian(s[^4..]) ^ zeroes) << 32;
        if (s.Length > 4)
        {
            // Drop the overlap and pad on the left with zero digits.
            uint first = BinaryPrimitives.ReadUInt32LittleEndian(s) ^ zeroes;
            digits |= first << (8 * (8 - s.Length));
        }

        // A high bit already set fails. Otherwise adding 0x80 - 10
        // sets that bit exactly for values >= 10, with no byte carry.
        ulong biased = unchecked(digits + 0x7676767676767676UL);
        if (((digits | biased) & 0x8080808080808080UL) != 0) throw new InvalidDataException();

        // Form 10*a+b in every other byte (max 99), then 100*ab+cd
        // in every other 16-bit lane (max 9999). No carry crosses lanes.
        ulong pairs = (digits * 10 + (digits >> 8)) & 0x00ff00ff00ff00ffUL;
        ulong groups = pairs * 100 + (pairs >> 16);
        return (int)(groups & 0xffff) * 10000 + (int)((groups >> 32) & 0xffff);
    }

    [MethodImpl(MethodImplOptions.AggressiveInlining)]
    private static int PackedDigit(byte c)
    {
        int digit = c - '0';
        if ((uint)digit > 9) throw new InvalidDataException();
        return digit;
    }
