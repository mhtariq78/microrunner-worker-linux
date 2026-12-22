# Install as /etc/profile.d/microrunner-url.sh. Local text-console login only.
case "$-" in
  *i*) case "$(tty 2>/dev/null)" in
    /dev/tty[1-6]) test ! -x /usr/local/bin/mr-worker || /usr/local/bin/mr-worker url --quiet ;;
  esac ;;
esac