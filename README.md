# instant-scala

`instant-scala` gives standalone Scala scripts a fast startup by building a
native executable with Scala CLI and GraalVM. Repeat runs start the cached
executable directly.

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

For each script, the cache key depends only on the main file's contents and
the optional `INSTANT_SCALA_CACHE_KEY` value. With an empty or unset value,
the key is the script's SHA-256 digest. Editing a dependency version in a
`//> using dep` line changes the script and therefore its key. Changing
timestamps or program arguments has no effect.

**Change from the previous version.** Scala CLI still processes directives
during compilation. The wrapper no longer parses `using file`, `using jar`
or `using resourceDir` to track external files. Changing only a helper file,
JAR or resource leaves the cached program unchanged.

When external inputs or your toolchain change, choose a new
`INSTANT_SCALA_CACHE_KEY` value and keep it for subsequent runs.
Returning to a previous value (including the empty default) can reuse an
older executable.

```sh
INSTANT_SCALA_CACHE_KEY=graalvm25-v2 instant-scala hello.scala Ada
```

On a cache miss, the runner locks the script's build directory and checks the
key again. It builds in a private temporary directory, rechecks the main
script, then publishes the executable with one rename. A failed build leaves
prior versions available for their own keys. The checks cannot detect a
script that changes and changes back between reads. Avoid editing inputs
during a build.

## Cache cleanup

Versions are retained until you remove them. When no builds or launches are in
progress, delete `.scala-build/instant-scala/hello.scala/` to clear one script
or `.scala-build/instant-scala/` to clear all scripts in that directory. The
older `.scala-build/bin/` and `.scala-build/hash/` entries are ignored.

## Tests

Run `python3 -B -m unittest discover -s tests -v` for the wrapper tests.
They use a temporary stand-in for Scala CLI and do not require GraalVM.
