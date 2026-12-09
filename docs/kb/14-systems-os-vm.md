# 14 · Systems: building an OS, VMs and low-level testing

> This chapter collects what the team learned while building hobby-os (a Linux-based OS with its own init, display server and apps, later ported from Rust to Zig), and while driving QEMU virtual machines from test scripts. It covers:
>
> - the boot chain without a boot loader
> - immutable A/B system images
> - kernel configuration, drivers and firmware
> - sound and Wi-Fi bring-up
> - above all, how to write end-to-end VM tests that do not lie
>
> An LLM agent writes kernel config fragments, QEMU command lines and test harnesses fluently. It is much weaker at knowing which of its assumptions the kernel silently dropped, which failure is the environment and which is the code, and when a "flaky" test is really a timing bug in the harness.
>
> The mental models below give you the ground truth to check it against.

## Mental models

### The kernel ABI is the compatibility boundary
"Linux compatible" means "runs programs and drivers written for Linux". That contract is the kernel's system-call, ioctl, `/proc` and `/sys` interface plus its in-tree drivers. A new kernel can never match it fully. Everything above it (PID 1, display server, shell, themes, update tool) is free to be new. So "our own OS" in practice means: pin an upstream LTS kernel, change only its config, and write your own userland.

```
 +--------------------------------------------+
 |  your apps, shell, display server, init    |  <- yours: free to design
 +--------------------------------------------+
 |  syscalls / ioctls / /proc / /sys / DRM    |  <- the ABI: do not touch
 +--------------------------------------------+
 |  upstream Linux kernel + drivers + firmware|  <- pinned, configured only
 +--------------------------------------------+
 |  UEFI firmware                             |
 +--------------------------------------------+
```

Static musl binaries fit this well. They need no libc in the image, so an initramfs can hold only the binaries.

### The boot chain without a boot loader
With `CONFIG_EFI_STUB` the kernel image is itself a PE/COFF EFI application. UEFI firmware can start it directly, with a built-in command line (`CONFIG_CMDLINE`) and even a built-in initramfs (`CONFIG_INITRAMFS_SOURCE`). No GRUB, no generated per-machine initramfs, no config file to corrupt.

```
UEFI firmware --(BootNext / BootOrder)--> kernel.efi (EFI stub)
     |                                        |  built-in cmdline: root=PARTLABEL=..., panic=10
     |                                        v
     |                               mount read-only EROFS slot (A or B), dm-verity checked
     |                                        v
     |                                   PID 1 (/init)
     +-- if the kernel panics: panic=10 reboots; BootNext is already consumed,
         so the firmware boots the old default. Fallback needs no software.
```

The design rule behind this: make "fall back" the default outcome and "commit" an explicit act. The firmware's one-time `BootNext` variable is cleared before the trial boot runs. Only a confirm service that runs on a healthy new system rewrites `BootOrder`.

### Built-in drivers probe before any filesystem exists
A driver compiled in (`=y`) probes during kernel start, before the root filesystem is mounted. If it calls `request_firmware()` then, there is no disk to read from, and the load fails (`Direct firmware load for X failed with error -2`, that is ENOENT). So firmware for built-in drivers must be inside the kernel image (`CONFIG_EXTRA_FIRMWARE`), or the device must be re-probed later, once the root filesystem holds the files. The drivers themselves declare which files they want (`MODULE_FIRMWARE`), and the build records those names in `modules.builtin.modinfo`. That list is the source of truth, not your memory of a GPU model.

### Kconfig is a resolver: your fragment is a request, not a fact
A config fragment says what you want. `merge_config.sh` and `olddefconfig` then resolve it against dependencies. An option whose dependencies are not met (for example a driver whose parent menu symbol is off) is dropped without an error. "Value of X is redefined by fragment" is not a failure either; it is a report of an override. The only truth is the resolved `.config` in the build tree. Always grep that file for the options you need.

### A VM is a set of host threads, and guest time is not your time
QEMU vCPUs are ordinary host threads. When the host is loaded, swapping or suspended, the guest stops running, but its clock catches up when it resumes. Inside the guest this looks like "time jumped". Any timer then fires: idle locks engage, timeouts expire, and keyboard auto-repeat sees a key that was "held" for 400 ms because its release arrived late. The guest program is behaving correctly. The test's assumption about timing is what broke.

```
host:   press ----[host stalls 500 ms]---- release
guest:  key down ......... 400 ms repeat delay -> 'c' 'c' ... key up
result: "doccs"
```

Two consequences follow. Send each input as a unit (press and release in one command). Synchronise every test step on an observable state in the guest, never on elapsed time.

### Every stream has backpressure
A pipe or socket has a finite buffer. If the reader stops reading, the writer blocks. In QEMU, a serial port connected to a socket client that does not read will stop draining the emulated UART; the guest's tty blocks; and the logfile written on the same path stops growing too. Whatever you connect to, you must drain.

### A long sequential end-to-end test reports one failure and many echoes
In a VM test that types into one running session, the first failed step leaves the UI in an unexpected state (a dialog open, a shell waiting at `> `, the screen locked). Every later step then fails for that reason. Triage only the first failure. If many unrelated checks fail at once, first look for one environmental cause: host suspend, load, disk full, OOM.

## Lessons

### OS architecture, boot and updates

#### "100% Linux compatible OS" means a real Linux kernel plus your own userland; confirm that reading first

**Seen in:** hobby-os (once, but it shaped the whole project)

**What happened:** The owner asked for a "modern 100% Linux compatible OS from scratch" with a built-in GUI, developed in a VM. The agent surfaced the two readings (write a kernel, or write everything above an upstream kernel) as a "Decision for you" before building.

**What's beneath:** Compatibility is defined by the kernel ABI (see the mental model). The approach that worked: pin an upstream LTS kernel (version and sha256 in `kernel/version.env`), apply only a config fragment, and build it inside a Docker image (the host lacked flex/bison, and Docker avoids sudo). PID 1 and a KMS display server were Rust static musl binaries (`x86_64-unknown-linux-musl`, only the `libc` crate, raw DRM ioctls copied from `drm_mode.h`). The initramfs booted in QEMU+KVM with virtio-gpu, keyboard and tablet. Tests were Python stdlib scripts driving QEMU through the serial log and QMP screenshots.

**Fix:** State the interpretation and get confirmation; then pin, configure, containerise the kernel build.

**Rule:** For "build our own X" requests where X has a standard ABI, decide explicitly which layer is yours before writing code.

**Working with the LLM:** Ambiguous, large asks deserve a short "decision for you" note from the model. Ask for it if it does not offer one.

#### Bootloader-less A/B updates: BootNext for a one-time trial, `panic=N` for automatic fallback

**Seen in:** hobby-os (design reused across later milestones)

**What happened:** The owner asked for an installed system that "learns from past mistakes": no GRUB scripts, no per-machine initramfs, no in-place updates that can brick the machine.

**What's beneath:** Conventional update failures come from mutable state in the boot path (boot-loader config, generated initramfs, a package manager editing the live root). The layout removes all of it: a GPT disk with an ESP holding the kernel as an EFI stub, two read-only EROFS system slots, and one data partition. The built-in command line is `root=PARTLABEL=hos-system-a rootfstype=erofs ro rootwait ... panic=10 hos.data=PARTLABEL=hos-data`. The update tool writes the idle slot, sets the firmware's `BootNext` variable through efivarfs, and reboots. If the new system comes up, a confirm service rewrites `BootOrder`. If it panics, `panic=10` reboots, and since `BootNext` was consumed, the firmware boots the old default. Partitions are found by GPT label from `/sys/class/block/*/uevent`. Project `hos.*` parameters use "last occurrence wins", so a VM launcher can override the built-in value by appending.

**Fix:** Build disk images sparse (`dd ... conv=notrunc,sparse`; a 23 MB file on the host).

**Rule:** Make fallback the default outcome of an update; commit only after the new system proves itself.

**Working with the LLM:** The owner's instruction became a project principle: each spec opens with a "Lessons" table of conventional failures and the design that prevents them. This is a strong prompt pattern for design work.

#### Split immutable system from mutable state at the partition level

**Seen in:** hobby-os (once)

**What happened:** The user asked "What's our OS file system?" and how it differs from Ubuntu.

**What's beneath:** The layout: FAT32 ESP with the EFI-stub kernel; two EROFS read-only slots verified block by block by dm-verity; one ext4 data partition for `/home`, `/var`, `/root` and an overlay upper dir for `/etc`; `/run` and `/tmp` on tmpfs; merged `/usr`. A read-only, hash-checked system cannot drift or be half-updated. The overlay keeps `/etc` editable. Factory reset is "wipe the data partition".

**Fix:** Use the kernel's own filesystems unchanged (keeps compatibility) and draw the system/state line at partitions.

**Rule:** For appliance-like systems, the system image is replaceable and verified; all state lives in one partition.

#### Measure the unpacked payload before you fix a partition size, and compress read-only images with a fast codec

**Seen in:** hobby-os (twice: Firefox, then compiler/Perl/Python)

**What happened:** After adding Firefox, `make disk` failed: `system image (499380224 bytes) exceeds its 256 MiB slot`. The plan had assumed "about 90 MB" from the download size. The fast-boot initramfs went from 43 MB to 179 MB and the VM needed `MEM=4G`. Later, after the compiler and scripting languages, the uncompressed image was 822 MiB of a 1024 MiB slot.

**What's beneath:** Slot size is fixed when the disk is partitioned; changing it on an installed laptop means reinstalling. So growth is a layout change, not a bigger file. A read-only image loses nothing by being compressed. The real trade-off is decompression speed against size: LZ4 decompresses faster than an SSD reads, while LZMA saves more but slows every read. dm-verity hashes the stored (compressed) blocks, so verification is unaffected. Measured: uncompressed 822 MiB; `-zlz4hc` 373 MiB in 44 s; `lz4hc,12` only about 1 MiB smaller and much slower; LZMA too slow to finish.

**Fix:** `mkfs.erofs --all-root -zlz4hc -C65536`; add the EROFS compression options to the kernel fragment so the build fails if they are missing; double slots to 2048 MiB with 8 GiB sparse test disks. A test that corrupted "one block of a program" broke, because it found the program by scanning raw disk bytes, which compression hides. It now asks `dump.erofs --path=/usr/bin/hos-demo -e` for the physical extent at build time.

**Rule:** Decide anything partition-shaped before the first real install, with measured headroom; tests that find data on disk must ask the filesystem for its layout.

**Working with the LLM:** The agent ran the size experiment and stopped the slow LZMA run instead of quoting typical ratios, and reported the plan-vs-reality gap openly instead of quietly squeezing the image. Ask for measurements, not "typical" numbers.

#### A USB stick can boot with no boot loader: EFI stub plus an embedded initramfs

**Seen in:** hobby-os (once)

**What happened:** The project rule was "no boot loader", and the installer medium had to boot on laptops.

**What's beneath:** `CONFIG_INITRAMFS_SOURCE=/path/live.cpio` links a cpio archive into the kernel image, so one EFI file (`\EFI\BOOT\BOOTX64.EFI`) carries kernel and root filesystem. A second partition (`hos-install`) holds the signed system bundle the updater uses, so the installed system is byte-identical to what tests install. The live system refuses to mount a data partition (detected because its root fs type is rootfs/tmpfs/ramfs in `/proc/mounts`), so booting the stick on an installed machine cannot touch its data. The installer writes nothing until a disk is named with `--erase`.

**Fix:** Build the cpio reproducibly: `find ... | LC_ALL=C sort -z | cpio --null -o -H newc -R 0:0`.

**Rule:** Sort and normalise owners in archives you embed; live and installer environments must not mount user data by default.

#### Decode "Attempted to kill init! exitcode=0x0000000b" as a signal, and always provide `/dev/console`

**Seen in:** hobby-os (once)

**What happened:** UEFI started the USB image, then the kernel printed `Warning: unable to open an initial console` and `Kernel panic - not syncing: Attempted to kill init! exitcode=0x0000000b`.

**What's beneath:** PID 1 must never exit; if it does, the kernel panics and reports its wait status. 0xb is 11, SIGSEGV: `/init` crashed within the first second. "Unable to open an initial console" means the embedded archive had no `/dev/console` node, so init started with fds 0, 1 and 2 closed. A program that writes to closed descriptors or assumes a console can crash before logging anything. Also, kbuild treats a regular file in `CONFIG_INITRAMFS_SOURCE` as a gen_init_cpio *list* unless it recognises a cpio archive; directories are walked. The agent read `usr/gen_initramfs.sh` and `usr/Makefile` to learn this.

**Fix:** Produce exactly the archive the kernel expects (newc, sorted, owners 0:0) with a `/dev/console` node, and make init attach a console itself if needed (mknod, open, dup2 onto 0-2).

**Rule:** Read panic exit codes as signals (0xb = SEGV, 0x9 = KILL); check how kbuild reads your initramfs source.

**Working with the LLM:** The model read the kernel's own scripts instead of guessing. Ask for that whenever the question is "how does the kernel interpret X".

#### Port a large system one component at a time behind a selector

**Seen in:** hobby-os-zig (core strategy of the Rust-to-Zig port)

**What happened:** About 40 Rust programs had to be rewritten in Zig. The kernel and runtime build takes hours and about 19 GB in Docker, and nothing could boot until everything was ported.

**What's beneath:** A big-bang rewrite cannot be checked until the end. Each program only has to keep its ABI: CLI, messages, sockets, file formats, and the exact log wording that the VM test greps for.

**Fix:** `tools/hos-bin.sh` takes each program from `zig-out/bin` if present, else from the Rust musl build. The new repo's `build/` symlinks the old checkout's kernel and runtime read-only. The full VM test runs after each batch. Scripts that read the version from `userland/Cargo.toml` had to read `build.zig.zon` (the test crashed with FileNotFoundError before boot). When the last Rust reader was gone, the bridge was removed, after snapshotting generated wallpapers and checking they came out byte-identical (`cmp`), and after a grep showed no reader of the old names left.

**Rule:** In a rewrite, swap one component at a time behind a selector, run the end-to-end test after each swap, and keep log text identical.

### Kernel configuration, drivers and firmware

#### Verify every config option in the resolved `.config`, because Kconfig drops what it cannot satisfy

**Seen in:** hobby-os (several times: HDA codecs, rtw88, firmware, VirtualBox question)

**What happened:** `CONFIG_RTW88_8822BE=y` vanished because the parent `CONFIG_RTW88=y` was not set. In another build, many `Value of CONFIG_... is redefined by fragment` blocks appeared before an exit 1, and they looked like the cause; the real error was a firmware check at the end of the log.

**What's beneath:** See the Kconfig mental model. Redefinition messages report overrides (`m` to `y` is intended); unmet dependencies remove options with no error.

**Fix:** After each build, grep the resolved `.config` for every option in the fragment, and read the tail of the build log, filtering out config noise.

**Rule:** The resolved `.config` is the truth; the fragment is only a wish.

#### Answer "will it run on VirtualBox/VMware?" by grepping the kernel config, and say "untested"

**Seen in:** hobby-os (twice)

**What happened:** The user asked whether Hobby-os runs on VirtualBox. Boot needs UEFI and AHCI (present); input needs PS/2/USB; network e1000 (present); graphics needs a DRM driver for the emulated adapter. The kernel had only virtio-gpu, bochs and simpledrm, no `vmwgfx` (VMware and VirtualBox VMSVGA) or `vboxvideo`. Later, testing in QEMU with `-vga vmware` logged `vmwgfx ... seems to be running on an unsupported hypervisor`, `Hardware has no pitchlock`, `probe ... failed with error -38`.

**What's beneath:** The Linux vmwgfx driver needs SVGA features and hypervisor detection that QEMU's old vmware-svga model does not provide. QEMU cannot stand in for VMware graphics. What QEMU imitates faithfully is the generic path: SATA/AHCI, e1000, PS/2, USB tablet, firmware framebuffer (simpledrm/efifb) and standard VGA (bochs).

**Fix:** Test those fallback paths; enable vmwgfx/vboxvideo/hyperv DRM and document them as untested; give a recipe (`VBoxManage convertfromraw build/disk.img hos.vdi --format VDI`, EFI-enabled 64-bit VM, SATA disk).

**Rule:** When you cannot test the real target, test the fallback path and state exactly what is untested and the likely failure point.

#### Derive the firmware list for built-in drivers from `modules.builtin.modinfo`, never by hand

**Seen in:** hobby-os (twice: GPU firmware, then Wi-Fi firmware)

**What happened:** A real laptop with an AMD GPU booted the stick on the firmware framebuffer only: amdgpu did not start because its firmware files were missing. The screen was slow and a second monitor could not be driven.

**What's beneath:** See "built-in drivers probe before any filesystem exists". Hand-picking firmware per GPU model is fragile; one missed file can leave a black screen after the driver has taken the display over from the firmware framebuffer.

**Fix:** Build the kernel once, then `tr '\0' '\n' < modules.builtin.modinfo | grep firmware=`. That gave 769 names (amdgpu 669, i915 58, r8169 26, ...). Extract exactly those from a pinned, checksummed linux-firmware tarball and rebuild with them embedded. Optional files the release lacks go in `kernel/firmware-absent.txt` with a reason each; any other absent file fails the build. The cost: 113 MB resident and a 27 MB compressed kernel. For Wi-Fi the firmware was too large for the kernel image (Intel alone about 325 MB), so it went into the root filesystem and init asks the kernel to re-probe devices without a driver once the files are on disk.

**Rule:** For a monolithic kernel, the drivers' own declarations define the firmware list; unexplained absences must fail the build.

**Working with the LLM:** The agent read `MODULE_FIRMWARE` and `request_firmware` call sites to decide whether each absent file mattered. That is the right depth for "is it optional?".

#### A firmware name the driver asks for may not exist in any release you have

**Seen in:** hobby-os (once)

**What happened:** The firmware builder rejected or could not find many Wi-Fi names. Directory entries in the tar listing (`ath11k/QCA6390/hw2.0/`) matched `*` patterns and failed the name validator. iwlwifi in this kernel declared `iwlwifi-sc-a0-fm-c0-c99.ucode`, but the pinned linux-firmware release carried only `c101` and later.

**What's beneath:** A driver declares only the newest firmware API version it understands, and constructs the name from macros (`FW_API_*`). If the firmware release has moved past it, the file can never load; only a newer kernel fixes that skew.

**Fix:** Skip `*/` entries; record truly absent names with the reason per family; read `iwl-drv.c` and the config files to confirm the naming rule before concluding a file is "missing".

**Rule:** Before calling a firmware file missing, read how the driver builds the name.

#### Read dmesg, not the console, and prove a new test can fail

**Seen in:** hobby-os (once)

**What happened:** A test meant to prove that every firmware file was present found no warnings in the serial log.

**What's beneath:** `Direct firmware load ... failed` is KERN_WARNING. A quiet console log level filters what is printed to the console, not what is stored in the ring buffer.

**Fix:** In the guest: `dmesg | sed -n 's/.*Direct firmware load for \([^ ]*\) failed.*/firmware-missing: \1/p' > /dev/ttyS0`, then compare the set to the allow list. To make the test meaningful, add a QEMU device whose driver needs firmware (`-nic user,model=i82551`; e100 needs `d102e_ucode.bin`) and show the test failing on the old kernel.

**Rule:** A test that has never failed has proven nothing; show it red against the unfixed code.

#### HD Audio needs codec drivers, not just the controller driver

**Seen in:** hobby-os (once)

**What happened:** On a real laptop the kernel said the HDA driver found no codecs; there was no sound card.

**What's beneath:** HD Audio has two layers. The controller (`snd_hda_intel`) enumerates a bus and finds codec chips. Each codec needs its own driver (Realtek, Conexant, IDT, Analog, Cirrus, VIA, Senarytech, or the generic parser) to become a playable device. Controller without codec driver means "enumerated but silent". In kernel 6.18 the codec options moved under `sound/hda/codecs/<vendor>/Kconfig`, so names from memory of older kernels can be wrong.

**Fix:** Read the Kconfig files in the extracted tree for exact symbols; enable the generic parser, family drivers, HDMI/DP audio and USB audio; check the resolved `.config`; add a `== sound ==` section to the boot report (card, codec, driver). Verified in QEMU with an `hda-duplex` device, which the generic parser handles.

**Rule:** Every driver you enable should come with a diagnostic line in the boot report, so the next silent machine explains itself.

#### When a build does unexpected work, diff its stamp inputs before you kill it

**Seen in:** hobby-os (once, also a stamp mistake in the Qt build)

**What happened:** A kernel-only change started rebuilding glibc and then the whole third-party chain (hours). The agent first suspected that the stamp hashed the kernel config.

**What's beneath:** A stamp build records a hash of its inputs (`sha256sum runtime/glibc.env tools/build-glibc.sh | sha256sum` against `build/runtime/.glibc-stamp`). Recomputing it showed the inputs had really changed since the last commit, so the rebuild was legitimate. In an earlier case, a hand-made "mark as built" stamp hashed different paths from the script, which triggered another full rebuild.

**Fix:** Recompute the stamp, check `git log` of the inputs, then decide.

**Rule:** Do not kill a multi-hour build on a hunch; if you write a stamp by hand, reuse the script's exact hashing.

### Userland subsystems: display, power, sound, network

#### After suspend, a KMS display server must set its mode again; and check each VM GPU's PM support

**Seen in:** hobby-os (once)

**What happened:** `echo mem > /sys/power/state` worked and QMP `system_wakeup` resumed the VM. Processes were sleeping normally, but typing after wake did not reach the terminal and the screen did not come back.

**What's beneath:** After S3 the device state is reset. A display server that did one modeset at start (CRTC + connector + framebuffer) must light the output again on resume; KMS state is not guaranteed across sleep unless the driver restores it. Separately, the kernel's virtio-gpu driver has no freeze/restore PM callbacks (found by grepping `drivers/gpu/drm/virtio/virtgpu_drv.c`), so resume cannot be fully tested on that GPU; the bochs/simpledrm path can.

**Fix:** Keep connector id, CRTC and buffer handle in the display object and re-run `SETCRTC` after waking. Lock the screen before sleeping, ask the admin daemon to suspend through a validated verb, log "awake again", and unlock only with the password. Put the suspend check in the VM-image test (bochs GPU).

**Rule:** For suspend features, check each test GPU driver's PM callbacks; lock before sleep, not after wake.

#### When a library demands a system group you deliberately lack, re-express what the group protected

**Seen in:** hobby-os (once)

**What happened:** `speaker-test` ran, but QEMU's recorded WAV was only the 44-byte header. The log said `The field ipc_gid must be a valid group (create group audio)`.

**What's beneath:** ALSA's default PCM goes through `dmix`, which mixes several programs into one card through a SysV shared-memory buffer. Its permissions default to group `audio`, mode 0660. Hobby-os has no `audio` group on purpose: membership would let one user listen to another user's microphone. The lookup failed, so dmix refused to open.

**Fix:** In the generated `/run/hos/sound/asound.conf`, set `ipc_gid`/`ipc_perm` to the session user's own group with mode 600, and record it as a design decision in the spec.

**Rule:** Ask what a missing group protected and express that with the project's own ownership model, instead of adding the group.

#### Prove audio works by measuring the recorded signal, and write ALSA card indices as numbers

**Seen in:** hobby-os (once)

**What happened:** Two failures in a row. ALSA logged `card is not a string` / `/etc/asound.conf may be old or corrupted` after init wrote `defaults.pcm.card Intel`. Then the VM test crashed reading the sample rate from the header of an empty WAV.

**What's beneath:** In ALSA config a bare identifier is a string only in some contexts; the stable form is the card index. Card ids can collide or contain odd characters. QEMU's `-audiodev wav` file only gets a valid header after audio flows, so a test must handle "nothing written yet" with a message, not a traceback.

**Fix:** Init picks the first non-HDMI playback card (a pure function with unit tests; names that merely start with "HDMI" are a trap) and writes its number only when the choice changes. The test parses the header defensively and measures the tone: 44100 Hz, loud for 2.9 s, zero crossings giving 440.0 Hz. A first guess ("mixer muted") was checked by dumping sample statistics before changing code.

**Rule:** Verify output by analysing it, not by a process exiting 0; measure a suspected cause before acting on it.

#### Test Wi-Fi with no hardware: two simulated radios, an access point in the same VM

**Seen in:** hobby-os (once)

**What happened:** QEMU cannot emulate Wi-Fi hardware, but the owner wanted `hos-net scan|join|forget|status` verified before touching a laptop.

**What's beneath:** The kernel's `mac80211_hwsim` creates virtual radios that can hear each other. Built in with `mac80211_hwsim.radios=0` on the built-in command line, it has no radios unless the test appends `radios=2`. In the guest, `wlan1` becomes an access point (`wpa_supplicant -D nl80211` with a `mode=2` network: WPA-PSK, RSN, CCMP; an IP address; BusyBox `udhcpd`); `wlan0` is the client. Both ends of the 4-way handshake and the DHCP lease run in one kernel, so the whole join path is deterministic. The test passphrase contains spaces and quotes on purpose, to catch quoting bugs. A scan requested while wpa_supplicant is busy returns `FAIL-BUSY` and must be retried.

**Fix:** As above, plus a debug harness (see "probe script" below) that added a foreground DHCP server and martian-packet logging to find where DHCP stopped.

**Rule:** When hardware cannot be emulated, look for a kernel simulator driver and put both ends of the protocol in one guest.

#### Persistent service state cannot live under `/run`; authenticate socket callers with `SO_PEERCRED`

**Seen in:** hobby-os (once)

**What happened:** The network service ran as an unprivileged account with a home in `/run/user/100`. Remembered Wi-Fi networks would vanish at reboot.

**What's beneath:** `/run` is tmpfs by design. Persistence needs a directory on the data partition owned by the service user. For access control, a Unix socket can report the peer's uid/gid/pid from the kernel (`SO_PEERCRED`); the client cannot forge it, unlike a username in the request.

**Fix:** Init gives each non-root service a private home, a runtime dir, a lasting directory, and a world-readable `/run/hos/<service>` for sockets. The control socket answers only root and login users. The passphrase prompt reads from `/dev/tty` with echo off, never stdin, and passphrases are never logged.

**Rule:** For every service, answer "what survives reboot, who may talk to me, where does my secret live?" before writing code.

### Driving QEMU from tests: mechanics

#### Drain any socket you connect to a QEMU chardev, and read results from the logfile

**Seen in:** hobby-os (once)

**What happened:** The harness connected to the serial socket (`-chardev socket,...,logfile=serial.log`) to type commands. Afterwards, log-based checks timed out although the guest had produced the output.

**What's beneath:** See "every stream has backpressure". With a client connected and not reading, QEMU stops draining the UART, the guest tty blocks, and the logfile stops growing.

**Fix:** While connected, a background thread reads and discards (`while console.recv(65536): pass`); close the socket when done.

**Rule:** An unread pipe or socket silently stalls its producer; always drain.

#### Send a key's press and release in one QMP command

**Seen in:** hobby-os-zig (about 4 times across suites before it was fixed)

**What happened:** Suites failed now and then with repeated letters: `note.txxxxxxt`, or `u` typed hundreds of times. Reruns passed. It happened when the host was busy.

**What's beneath:** The harness sent key-down and key-up as two separate QEMU commands. A host stall between them made the guest see a held key, so the display server's software repeat started. See the VM-time mental model. A real keyboard cannot produce a zero-length press, but a single `input-send-event` with both events delivers them in one evdev report.

**Fix:** One `input-send-event` per key containing press and release. The product-side fix (time key repeat from event timestamps, not from when events were read) stays on the TODO list.

**Rule:** If a test flakes only under load, inspect what the harness does between steps; inject input as whole units.

**Working with the LLM:** The agent reran and confirmed the known TODO before changing anything, which was correct, but the flake cost about three reruns across sessions first. Once a flake repeats, fix it at its source.

#### Step and wait: never fire input bursts or sleep-then-assert in a GUI test

**Seen in:** hobby-os (several times: file manager, wastebasket, Firefox setup, password prompts)

**What happened:** "files: the keys did not select and open /usr" with the note "selection was on row 14, not 13 (a key repeated)". A typed confirmation word arrived as `emptty`, so a correct app "emptied nothing". Commands typed right after resume were lost; Firefox setup lines typed at 40 characters per second dropped a quote; long typed commands overflowed what QEMU's key injection handles in one go.

**What's beneath:** The test sent 13 Down presses in a burst and assumed keystroke timing the hypervisor does not guarantee. It also typed before the guest was reading.

**Fix:** Press one key, wait until the observable state changes (highlight row, a log line), then press the next. Wait for a log line saying the prompt opened before typing a word; if it arrives mangled, retype once and print a `note:`. Add app log lines such as "asked to empty" and "answer was not empty" (never log the typed text). Use a batched `type_keys(*keys(text), "ret")` helper and send long input a few dozen keys at a time.

**Rule:** Gate every input step on observed guest state, never on elapsed time; make the app log enough to tell "question never opened" from "answer wrong".

**Working with the LLM:** "Fails the same way twice, so it is not a one-off" is the right heuristic. The agent also said honestly that the retry path was never exercised, so the lag theory stayed unconfirmed.

#### Give an interactive QEMU window only an absolute pointer device

**Seen in:** hobby-os (once)

**What happened:** The user could not move the mouse out of the VM window after the first click.

**What's beneath:** QEMU's GTK/SDL UI grabs the host pointer whenever the guest has a relative pointing device, because relative motion cannot map to host coordinates. An absolute device (usb-tablet, virtio-tablet) reports positions, so the cursor glides in and out. The VM had both; the relative mouse existed only for automated tests.

**Fix:** Windowed targets attach only the tablet; headless test runs keep the relative mouse. Ctrl+Alt+G releases a grab.

**Rule:** Keep "test hardware" and "human hardware" separate in VM launch scripts.

#### QEMU GTK display sets a tiny guest resolution; and a snap-packaged IDE poisons GTK apps launched from it

**Seen in:** hobby-os (across sessions)

**What happened:** `make run` opened at 640x480. Launching QEMU from the VS Code (snap) terminal also needed GTK environment cleanup.

**What's beneath:** With `-display gtk`, the window size is fed to the guest as the preferred mode through virtio-gpu EDID, so a small first window gives a small guest screen. The snap-packaged VS Code exports `GTK_PATH`, `GDK_PIXBUF_MODULE_FILE`, `GIO_MODULE_DIR`, `LOCPATH` and `XDG_DATA_DIRS` pointing into `/snap/...`, and host GTK apps launched from its terminal load incompatible modules from there.

**Fix:** Use `-display sdl` for windowed runs (came up at 1280x660). Keep a `sanitize_gui_env` step that restores each `*_VSCODE_SNAP_ORIG` value or unsets the snap path. While a verify was running, launch QEMU directly from existing artefacts instead of `make run`, which would rebuild files the running test uses.

**Rule:** Sanitise snap-injected GTK/GIO variables before launching host GUI tools; never invoke a build target that rewrites artefacts a running test uses.

#### Reuse the test harness as a library for one-off, timestamped probes

**Seen in:** hobby-os, hobby-os-zig (several times: Firefox, USB touchpad, Wi-Fi)

**What happened:** The full suite takes 30 minutes or more and reports only pass/fail per check. A touchpad recording was wrong, and it was unclear whether the admin service, the client or the fake device was at fault.

**What's beneath:** One boot that tests one hypothesis, with timestamps and stderr, takes minutes instead of a suite run.

**Fix:** A scratch Python script imports `vm-test.py`'s VM class, boots once with the test's settings, and types one line that wraps each step in `date +%s.%N | hos-admin tee /dev/ttyS0`, adds `2>&1` and `echo status-$?`. The serial log then showed `panic: integer overflow` and `status-134`. Run it with `python3 -I` and `timeout`. Take `screendump`s at each step when the problem is visual.

**Rule:** Always route a probed command's stderr and exit status to somewhere you can read.

#### When a step silently does nothing, look at the screen; verify sandboxing from `/proc`

**Seen in:** hobby-os (once)

**What happened:** In the Firefox check, the page part passed but a command typed into the terminal never ran, and Ctrl+Q left Firefox open for 60 s.

**What's beneath:** Ctrl+Q opens a "Close window and quit Firefox?" dialog that needs Enter; only a screenshot shows modal state. For sandbox claims, the kernel is the independent witness: compare `readlink /proc/<pid>/ns/user` and `/ns/net`, `/proc/<pid>/root`, and `Seccomp:`/`NoNewPrivs:` in `/proc/<pid>/status` for every content process.

**Fix:** Answer the dialog as a user would (Ctrl+Q, Enter) and judge isolation from `/proc`.

**Rule:** Look at the screen before changing code; verify isolation from the kernel, not from the app's logs.

#### Manual fixes inside a checkpointed VM are lost on the next reset

**Seen in:** a YouTube recording pipeline (once)

**What happened:** A fix was applied inside the running VM, but the recording chain restores an older `ready` checkpoint that lacks it.

**Fix:** Check which checkpoint the chain restores; put the fix in the chain's setup step and the provisioning script.

**Rule:** Any change made by hand inside a VM must also go into provisioning, or the next reset silently undoes it.

#### A scripted ISO download can "succeed" with an HTML error page

**Seen in:** an RPA experiment (once)

**What happened:** `quickget windows 11` exited 0, but there was no Windows ISO and `virtio-win.iso` was 4.4 KB. The log said `Microsoft blocked the automated download request based on your IP address`.

**What's beneath:** quickget continues VM creation after a blocked download, so exit 0 says nothing about the artefact. The 4.4 KB file was an error page saved under an ISO name.

**Fix:** Check `file` and size of every downloaded image; ask the user to download in a browser. For quickemu without sudo: pin a quickemu tag, add a `mkisofs` wrapper (`exec xorriso -as mkisofs "$@"`), skip the virtual TPM when `swtpm` is missing, and rebuild the unattended ISO when its setup script changes.

**Rule:** After any scripted download, verify type and size; exit code 0 alone proves nothing.

#### When a later phase overwrites the test log, read what the guest persisted

**Seen in:** hobby-os (once)

**What happened:** `make test-usb` passed, but the sound section was missing from `serial.log`: the test's second boot had overwritten the first boot's log.

**Fix:** The live system had saved its report on the stick image: `head -c $((130<<20)) build/test-usb/stick.img | grep -a -A6 "^== sound =="`. `grep -a` treats binary as text; `head -c` bounds the scan.

**Rule:** When logs are clobbered, look for artefacts the guest itself wrote.

### Flaky end-to-end tests: separating environment from code

#### A cascade of unrelated failures usually has one environmental cause: check for host suspend and load first

**Seen in:** hobby-os (several times across sessions)

**What happened:** A 25-minute `make verify` failed with "alice could not add a user", "hos-admin did not accept the password", "idle lock: the screen locked by itself". Another time, a 2-hour suite failed in the `sand` theme with repeated keys, Firefox processes left behind, and a terminal stuck at BusyBox's `> ` continuation prompt, minutes after the `default` theme passed. The host was at load 26 on 12 cores with 2 GB free (video renders and an ERP worker running). Other times the laptop had suspended for about 30 minutes.

**What's beneath:** See the VM-time mental model. After resume the guest clock jumps, the 10-minute idle lock fires, and every later typing step fails. Under load, a repeated quote leaves the shell waiting at `> `, and everything after fails.

**Fix:** Before debugging, check `uptime`, `free -g`, `ps --sort=-pcpu`, `journalctl -k | grep -i 'PM:\|suspend'`, and file times against serial-log timestamps. Keep the failed log. Gate the rerun on a quiet host:
```sh
for i in $(seq 1 360); do l=$(cut -d' ' -f1 /proc/loadavg | cut -d. -f1)
  m=$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)
  [ "$l" -lt 4 ] && [ "$m" -ge 6 ] && break; sleep 20; done
make verify > build/verify.log 2>&1; echo "exit=$?" >> build/verify.log
```
Commit only after `exit=0`. Consider `systemd-inhibit` to stop suspend during long runs.

**Rule:** One rerun on a quiet machine is allowed; a second failure on a quiet machine is a real regression to investigate.

**Working with the LLM:** Good behaviour seen: the agent said "I haven't confirmed it's a flake", set its stop-rerunning rule in advance, and saved a project memory ("idle-lock/password cascade = host slept; check, then rerun"). Ask the model to state its rerun rule before it reruns.

#### Capture state on failure and loop until it reproduces; do not commit until the flake is explained

**Seen in:** hobby-os (several times)

**What happened:** After new wastebasket steps, runs failed intermittently: a close button "did not close", the Files window ignored keys, "200 pixels changed outside the cursor rectangles", and a typed folder name arrived as `doccs`.

**What's beneath:** Several causes overlapped. The host had 5.4 GB in swap and load 5-9 (a browser, downloads, an IDE indexer at 40% for 14 hours), so a key release arrived more than 400 ms after its press and the app correctly repeated it. There was also a real test race: the editor window is first titled "FeatherPad" and only later retitled with the file path; the test waited for the path title, missed it, and typed later steps into the editor. One form stayed unexplained.

**Fix:** A screendump at the failure point; loop `make test` up to 6-8 times, stopping on the target failure and copying its serial log; temporary debug logging (removed before commit); correlate with `/proc/loadavg`, `free -m`, `vmstat`. Fix the title race by accepting either title. Keep the feature uncommitted and report what is still unexplained.

**Rule:** Never "rerun until green" without capturing state; repeated failure at the same step is real.

**Working with the LLM:** Relaxing a test to accept "whatever name was created" can hide key-repeat duplication. The agent flagged that change as provisional rather than calling it fixed. Push back if the model loosens an assertion to get green.

#### If a check passes alone but fails in the suite, it inherits state: make it establish its own preconditions

**Seen in:** hobby-os (several times)

**What happened:** Developer-tool checks ("curl did not fetch over HTTP", "ssh-keygen did not make a key") failed in the full verify but passed alone. The serial log showed password prompts.

**What's beneath:** The checks used an admin tool that relies on a recent authentication, like sudo's timestamp. Alone, the step before had just authenticated; in the long run the cache had expired.

**Fix:** Start the check with `problems = admin_authenticate(vm)`; clean up files a repeated key could leave behind; capture the screen on failure.

**Rule:** Each check sets up the state it needs (auth caches, files, focus); never rely on what the previous step left.

#### Adding one global item ripples through every test that enumerates the set; anchor probes to elements

**Seen in:** hobby-os (several times)

**What happened:** After Firefox joined the image, about 8 unrelated-looking checks failed: "app menu does not list every application", "typing `e` did not list the five applications", "Shift+Enter and Enter did not open note.txt with Geany", then file-manager failures. Later, fitting new windows to the screen moved the terminal and broke a cursor-shape probe that expected bare desktop at a fixed spot.

**What's beneath:** Tests hard-coded the application list and the order of "open with" candidates (Firefox now came first). One early failure left the UI in a different state, so later steps cascaded. The cursor probe depended on where a window happened not to be.

**Fix:** Read the first failure; update the expected list and spec; add a Tab past Firefox; move the probe onto the terminal's title bar, a place defined by the thing under test.

**Rule:** Triage from the first failure only; anchor probes to UI elements, not to coordinates that happen to be empty.

#### When the visual design changes, move the pixel assertions in the same commit, and check invariants

**Seen in:** hobby-os-zig (several times: panel, terminal, file manager)

**What happened:** The first boot of the new display server design failed screenshot checks. The test read colours from the old theme file and used old geometry; soft shadows changed title-bar pixels, so "which window is focused" could no longer be read from the title colour.

**Fix:** Read role colours through a `display_color()` helper from the new theme; take frame metrics from a table that mirrors `windows.zig` (with a comment pointing at the source); find the focused window by its accent line.

**Rule:** Probe stable invariants (an accent line, a role colour), not pixels that shadows or anti-aliasing change.

**Working with the LLM:** The agent first looked at the screenshot itself to tell a rendering bug from an outdated check. Insist on that before the model edits a test to match new output.

#### On a small host, run one heavy job at a time

**Seen in:** hobby-os-zig (several times)

**What happened:** The host had 15 GB RAM (11 used) and a 90% full disk. Each test compile used about 500 MB, a VM 4 GB, and gzip -9 of a 300 MB initramfs took minutes. Parallel work slowed runs until the terminal repeated keys.

**What's beneath:** `zig build test` compiles many test binaries in parallel, and guests are memory-hungry. Overcommitting causes OOM kills or slows the guest until timing tests flake.

**Fix:** Chain VM runs in one background job (`disk && update && vm-image`). While a VM runs, test only the module you changed (`zig test -Mroot=src/panel/panel.zig ...`). Check `free -g` and `df -h` first. Do not run two QEMU suites in parallel.

**Rule:** Keep peak memory within the host and test timing representative; scope test runs to the changed module while a VM is up.

## Checklist

- State which layer is yours (kernel vs userland) before starting any "own OS" work.
- Pin kernel and firmware releases with version and sha256.
- Grep the resolved `.config` for every option in your fragment after each build.
- Read the tail of a build log first; config redefinition messages are not errors.
- Derive embedded firmware from `modules.builtin.modinfo`; fail the build on unexplained absences.
- Read driver source before calling a firmware file "missing".
- Decode a PID 1 panic exit code as a signal number.
- Include `/dev/console` in any initramfs, and build cpio archives sorted with owners 0:0.
- Measure the unpacked payload before sizing a partition; decide partition layout before the first install.
- Make update fallback automatic (BootNext + `panic=N`) and commit explicit.
- Re-set the display mode after resume; check the GPU driver's PM callbacks.
- Verify audio, firmware and sandboxing by measurement (signal analysis, dmesg, `/proc`), not by exit code.
- Drain every socket or pipe you connect to.
- Send each key press and release in one QMP command.
- Wait for observable guest state before each input step; never sleep then assert.
- Give windowed VMs only an absolute pointer.
- Before debugging a VM-test cascade, check host suspend, load, memory and disk.
- Allow one rerun on a quiet host; investigate a second failure.
- Triage only the first failure in a sequential suite.
- Make each check establish its own preconditions.
- Move screenshot assertions in the same commit as the visual change; probe invariants.
- Put any change made inside a VM into provisioning.
- Check `file` and size of every downloaded image.
- Run one VM or heavy build at a time on a small host.
- Prove a new test fails against the unfixed code.

## Rules for CLAUDE.md

- Before building OS-level features, state whether you are changing the kernel or only userland, and wait for confirmation if it is not written down.
- After editing a kernel config fragment, grep the resolved `.config` for every option you added and report any that did not take effect.
- Never hand-pick firmware files; derive them from `modules.builtin.modinfo` and record every absent file with a reason.
- Read kernel or upstream tool source before you write behavioural claims (exit codes, file formats, name rules) into a spec.
- In VM tests, send each key press and release together, and wait for an observable guest state before each step. Never use fixed sleeps before an assertion.
- When many VM checks fail at once, first check host suspend (`journalctl -k | grep -i suspend`), load (`/proc/loadavg`), memory and disk, and report it before touching code.
- You may rerun a failed end-to-end suite once on a quiet host. If it fails again, treat it as a real regression. State this rule before rerunning.
- Do not commit a change while an intermittent test failure it might cause is unexplained; report what is still unknown.
- Do not loosen a test assertion to get a pass without saying that it is provisional and what it might hide.
- Never run a build target that rewrites artefacts a running test or VM is using; launch from existing artefacts instead.
- Do not run two QEMU suites or a full test build alongside a running VM on this host.
- Any change made by hand inside a VM must also go into the provisioning script.
- For one-off VM investigations, write a scratch probe that imports the test harness, and capture stderr and exit status with timestamps.
- Show every new test failing against the unfixed code before you trust it.
- Say "untested" for any hardware path you could not exercise, and name the likely failure point.
