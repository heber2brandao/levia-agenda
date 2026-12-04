function tlv(id: string, value: string): string {
  const len = String(value.length).padStart(2, "0");
  return `${id}${len}${value}`;
}

function cleanAscii(value: string, maxLen: number, fallback: string): string {
  const normalized = value
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9 ]/g, "")
    .trim()
    .slice(0, maxLen);
  return normalized || fallback;
}

function crc16(payload: string): string {
  let crc = 0xffff;
  for (let i = 0; i < payload.length; i++) {
    crc ^= payload.charCodeAt(i) << 8;
    for (let j = 0; j < 8; j++) {
      crc = crc & 0x8000 ? ((crc << 1) ^ 0x1021) & 0xffff : (crc << 1) & 0xffff;
    }
  }
  return crc.toString(16).toUpperCase().padStart(4, "0");
}

export function buildPixCopyPaste({
  pixKey,
  holderName,
  amountCents,
}: {
  pixKey: string;
  holderName?: string | null;
  amountCents: number;
}): string {
  const merchantAccount = tlv("00", "br.gov.bcb.pix") + tlv("01", pixKey.trim());
  const amount = (amountCents / 100).toFixed(2);
  const body =
    tlv("00", "01") +
    tlv("26", merchantAccount) +
    tlv("52", "0000") +
    tlv("53", "986") +
    (amountCents > 0 ? tlv("54", amount) : "") +
    tlv("58", "BR") +
    tlv("59", cleanAscii(holderName || "ATENDIMENTO", 25, "ATENDIMENTO")) +
    tlv("60", "BRASIL") +
    tlv("62", tlv("05", "***")) +
    "6304";
  return body + crc16(body);
}
