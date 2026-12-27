    static void CheckDigits()
    {
        int checks = 0;
        void Verify(string text, bool charsOnly = false)
        {
            // Every sample has at most eight digits. Check syntax before the cap.
            int value = text.All(char.IsAsciiDigit)
                ? int.Parse(text, System.Globalization.CultureInfo.InvariantCulture) : -1;
            Input[] input = [new Input(text)];
            foreach (var (name, run) in Readers)
            {
                if (charsOnly && !name.EndsWith("Char", StringComparison.Ordinal)) continue;
                checks++;
                long actual;
                try { actual = run(input, 1); }
                catch (InvalidDataException) when (value == -1) { continue; }
                catch (Rejection ex) when (value > Limit && ex.Status == 413) { continue; }
                if (value < 0 || value > Limit || actual != value)
                    throw new InvalidDataException($"{name} returned {actual} for {System.Text.Json.JsonSerializer.Serialize(text)}");
            }
        }

        void Substitute(string seed)
        {
            char[] digits = seed.ToCharArray();
            for (int i = 0; i < digits.Length; i++)
            {
                for (int b = 0; b <= byte.MaxValue; b++)
                {
                    digits[i] = (char)b;
                    Verify(new string(digits));
                }
                // Include non-ASCII digits and code units whose low byte looks like a digit.
                foreach (char c in "\u0130\u0139\u0661\uff19\uffff")
                {
                    digits[i] = c;
                    Verify(new string(digits), charsOnly: true);
                }
                digits[i] = seed[i];
            }
        }

        var random = new Random(312);
        for (int length = 1; length <= 8; length++)
        {
            Substitute("16777216"[..length]);
            for (int sample = 0; sample < 64; sample++)
            {
                var digits = new char[length];
                for (int i = 0; i < length; i++) digits[i] = (char)('0' + random.Next(10));
                Verify(new string(digits));
            }
        }
        Substitute("16777217");
        Console.Error.WriteLine($"{checks} grouped decimal reader checks passed");
    }
