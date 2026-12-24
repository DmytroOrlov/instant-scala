# instant-scala

`instant-scala` builds a Scala script into a native executable with Scala CLI
and GraalVM. Repeat runs start the cached executable directly. Switching back
to a previously built version reuses its executable too.

## Installation and usage

Put the executable `instant-scala` on your `PATH`. You'll need Bash,
`sha256sum` or `shasum`, and a working `scala-cli --power package --native-image`
setup. Builds also require `flock` (Linux) or `lockf` with file descriptor
support (recent macOS). Cache hits work without Scala CLI or a lock.

Save this as `hello.scala`.

```scala
#!/usr/bin/env -S instant-scala
//> using scala "3.9.0"

@main def hello(name: String) = println(s"Hello, $name!")
```

```sh
chmod +x hello.scala
./hello.scala Ada
instant-scala hello.scala "Ada Lovelace"
```

The general form is `instant-scala FILE [ARG ...]`. Compilation runs in the
script's directory with its output sent to stderr. The program runs in the
caller's directory with the original arguments, stdin and stdout. Its exit
status becomes the exit status of the command.

## What triggers a build?

Each executable lives beside the script under
`.scala-build/instant-scala/<filename>/<sha256>/program`. Only run scripts in
directories where you trust the source and the cache.

- For a self-contained script, the key is the SHA-256 digest of its bytes.
  Changing timestamps or program arguments has no effect.
- For direct `//> using file`, `//> using jar` and `//> using resourceDir`
  directives in the main script, the key also includes local file paths and
  contents. Use literal paths, with double quotes around paths containing
  spaces. Directory scans include subdirectories and skip `.scala-build` and
  `.bsp`. This mode uses `find -print0` and `sort -z`.
- For other inputs, set `INSTANT_SCALA_CACHE_KEY` to an extra identifier and
  change it when those inputs change. Examples include directives inside
  included files, mutable remote dependencies, compiler upgrades and target
  architecture changes. Keep the same value on subsequent runs to reuse that
  build. Unsetting it selects the default cache again.

```sh
INSTANT_SCALA_CACHE_KEY=graalvm25-v2 instant-scala hello.scala Ada
```

On a cache miss, the runner locks the script's build directory and checks the
key again. It builds in a private temporary directory, rechecks the inputs,
then publishes the executable with one rename. A failed build leaves prior
versions available for their own keys. The checks cannot detect a file that
changes and changes back between reads. Avoid editing inputs during a build.

## Cache cleanup

Versions are retained until you remove them. When no builds or launches are in
progress, delete `.scala-build/instant-scala/hello.scala/` to clear one script
or `.scala-build/instant-scala/` to clear all scripts in that directory. The
older `.scala-build/bin/` and `.scala-build/hash/` entries are ignored.

## Tests

Run `python3 -B -m unittest discover -s tests -v` for the wrapper tests.
They use a temporary stand-in for Scala CLI and do not require GraalVM.
