    // The caller supplies one to eight bytes or chars and checks the final limit.
    static int Pairs<T>(ReadOnlySpan<T> s) where T : System.Numerics.IBinaryInteger<T>
    {
        if (s.Length <= 4) return PairsPrefix(s);
        return PairsPrefix(s[..^4]) * 10_000 + PairsFour(s[^4], s[^3], s[^2], s[^1]);
    }

    static int PairsPrefix<T>(ReadOnlySpan<T> s) where T : System.Numerics.IBinaryInteger<T> =>
        s.Length switch
        {
            1 => PairsOne(s[0]),
            2 => PairsTwo(s[0], s[1]),
            3 => PairsOne(s[0]) * 100 + PairsTwo(s[1], s[2]),
            4 => PairsFour(s[0], s[1], s[2], s[3]),
            _ => throw new InvalidDataException()
        };

    static int PairsOne<T>(T a) where T : System.Numerics.IBinaryInteger<T>
    {
        int x = int.CreateChecked(a) - '0';
        if (unchecked((uint)x) > 9) throw new InvalidDataException();
        return x;
    }

    static int PairsTwo<T>(T a, T b) where T : System.Numerics.IBinaryInteger<T>
    {
        int x = int.CreateChecked(a) - '0';
        int y = int.CreateChecked(b) - '0';
        if (unchecked((uint)x) > 9 | unchecked((uint)y) > 9) throw new InvalidDataException();
        return x * 10 + y;
    }

    static int PairsFour<T>(T a, T b, T c, T d) where T : System.Numerics.IBinaryInteger<T> =>
        PairsTwo(a, b) * 100 + PairsTwo(c, d);
