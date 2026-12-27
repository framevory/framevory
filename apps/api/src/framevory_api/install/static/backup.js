import {
  STORED,
  byId,
  compact,
  field,
  problem,
  required,
  set,
  storedHint,
  value,
  visible,
} from "./form.js";

const REPEATS = { "*": "daily", 0: "weekly", 7: "weekly" };

/** Read a schedule that the page can show as a day and a time. */
function parse(cron) {
  const match = /^(\d{1,2}) (\d{1,2}) \* \* ([*07])$/.exec(cron.trim());
  if (!match) return { frequency: "custom", time: "03:00" };
  const [, minute, hour, day] = match;
  return {
    frequency: REPEATS[day],
    time: `${hour.padStart(2, "0")}:${minute.padStart(2, "0")}`,
  };
}

function schedule() {
  const frequency = field("backup_frequency").value;
  if (frequency === "custom") return value("backup_cron");
  const [hour, minute] = (value("backup_time") ?? "").split(":").map(Number);
  if (Number.isNaN(hour) || minute === undefined) return null;
  return `${minute} ${hour} * * ${frequency === "weekly" ? "0" : "*"}`;
}

export const backups = {
  id: "backups",
  title: "Backups",
  errors: ["backup"],

  fill({ defaults, stored }) {
    const current = defaults.backup ?? {};
    const repository = current.repository ?? null;
    this.repository = repository;
    this.stored = stored;
    this.hidden = repository === null && stored.backup_target;
    const remote = this.hidden || /^(s3|rest):/.test(repository ?? "");
    const enabled = current.enabled ?? true;
    field("backup_target").value = enabled ? (remote ? "remote" : "folder") : "off";
    set("backup_folder", remote ? "" : repository);
    set("backup_remote", remote ? repository : "");
    if (this.hidden) field("backup_remote").placeholder = STORED;
    const cron = current.schedule ?? "0 3 * * *";
    const { frequency, time } = parse(cron);
    set("backup_frequency", frequency);
    set("backup_time", time);
    set("backup_cron", cron);
    set("backup_retention_days", current.retention_days ?? 14);
    storedHint("backup_s3_access_key", stored.backup_s3_access_key);
    storedHint("backup_s3_secret_key", stored.backup_s3_access_key);
  },

  update() {
    const target = field("backup_target").value;
    visible("backup-fields", target !== "off");
    visible("backup-folder-field", target === "folder");
    visible("backup-remote-field", target === "remote");
    visible("backup-s3-fields", target === "remote" && !!value("backup_remote")?.startsWith("s3:"));
    const custom = field("backup_frequency").value === "custom";
    visible("backup-time-field", !custom);
    visible("backup-cron-field", custom);
  },

  answers() {
    const target = field("backup_target").value;
    if (target === "off") {
      return { backup: compact({ enabled: false, repository: this.repository }) };
    }
    const repository = value(target === "folder" ? "backup_folder" : "backup_remote");
    const keys = target === "remote" && repository?.startsWith("s3:");
    return {
      backup: compact({
        enabled: true,
        repository,
        schedule: schedule(),
        retention_days: value("backup_retention_days"),
        s3_access_key: keys ? value("backup_s3_access_key") : null,
        s3_secret_key: keys ? value("backup_s3_secret_key") : null,
      }),
    };
  },

  problems() {
    const target = field("backup_target").value;
    if (target === "off") return [];
    const found = [];
    const input = field(target === "folder" ? "backup_folder" : "backup_remote");
    const place = input.value.trim();
    if (target === "folder" && !place) {
      const summary = "Backups are on, but no backup folder is selected.";
      found.push(problem(input, "Enter a folder, or select No backups now.", summary));
    } else if (target === "folder" && !place.startsWith("/")) {
      found.push(problem(input, "Enter a path that starts with /."));
    } else if (target === "remote" && !place && !this.hidden) {
      const summary = "Backups are on, but the backup address is missing.";
      found.push(problem(input, "Enter an address, or select No backups now.", summary));
    } else if (target === "remote" && place && !/^(s3|rest):/.test(place)) {
      found.push(problem(input, "Enter an address that starts with s3: or rest:."));
    }
    if (target === "remote" && place.startsWith("s3:") && !this.stored.backup_s3_access_key) {
      found.push(...required("backup_s3_access_key", "Enter the access key."));
      found.push(...required("backup_s3_secret_key", "Enter the secret key."));
    }
    if (schedule() === null) {
      const custom = field("backup_frequency").value === "custom";
      const time = field(custom ? "backup_cron" : "backup_time");
      found.push(problem(time, custom ? "Enter a schedule." : "Enter a time."));
    }
    const days = Number(value("backup_retention_days"));
    if (!Number.isInteger(days) || days < 1 || days > 3650) {
      found.push(problem(field("backup_retention_days"), "Enter a number from 1 to 3650."));
    }
    return found;
  },

  actions() {
    const off = () => {
      field("backup_target").value = "off";
      byId("setup").dispatchEvent(new Event("change"));
    };
    const folder = field("backup_target").value === "folder";
    return [
      { label: folder ? "Select a folder" : "Enter the address" },
      { label: "Turn backups off", run: off },
    ];
  },

  summary() {
    const target = field("backup_target").value;
    if (target === "off") return ["Backups are off."];
    const place = value(target === "folder" ? "backup_folder" : "backup_remote");
    const chosen = field("backup_frequency");
    const custom = chosen.value === "custom";
    const when = custom
      ? `Schedule ${value("backup_cron")}`
      : `${chosen.selectedOptions[0].text} at ${value("backup_time")}`;
    const days = value("backup_retention_days");
    return [
      place ?? "The stored backup address",
      `${when}. Framevory keeps each backup for ${days} ${days === "1" ? "day" : "days"}.`,
    ];
  },
};
