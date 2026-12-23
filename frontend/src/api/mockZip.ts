// Mock exports are small. Write a UTF-8, uncompressed ZIP without a runtime dependency.
const crcTable = Array.from({ length: 256 }, (_, byte) => {
  let crc = byte
  for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0)
  return crc
})

export function mockZip(entries: Map<string, string | ArrayBuffer>) {
  const encoder = new TextEncoder()
  const local: BlobPart[] = []
  const directory: BlobPart[] = []
  let offset = 0
  let directorySize = 0
  for (const [path, content] of entries) {
    const name = encoder.encode(path)
    const bytes = typeof content === 'string' ? encoder.encode(content) : new Uint8Array(content)
    let crc = 0xffffffff
    for (const byte of bytes) crc = (crc >>> 8) ^ crcTable[(crc ^ byte) & 0xff]
    crc = (crc ^ 0xffffffff) >>> 0
    const file = new DataView(new ArrayBuffer(30))
    file.setUint32(0, 0x04034b50, true)
    file.setUint16(4, 20, true)
    file.setUint16(6, 0x800, true) // UTF-8 filename
    file.setUint16(12, 0x21, true) // 1980-01-01, DOS date
    file.setUint32(14, crc, true)
    file.setUint32(18, bytes.length, true)
    file.setUint32(22, bytes.length, true)
    file.setUint16(26, name.length, true)
    const central = new DataView(new ArrayBuffer(46))
    central.setUint32(0, 0x02014b50, true)
    central.setUint16(4, 20, true)
    new Uint8Array(central.buffer).set(new Uint8Array(file.buffer, 4, 26), 6)
    central.setUint32(42, offset, true)
    local.push(file.buffer, name, bytes)
    directory.push(central.buffer, name)
    offset += file.byteLength + name.length + bytes.length
    directorySize += central.byteLength + name.length
  }
  const end = new DataView(new ArrayBuffer(22))
  end.setUint32(0, 0x06054b50, true)
  end.setUint16(8, entries.size, true)
  end.setUint16(10, entries.size, true)
  end.setUint32(12, directorySize, true)
  end.setUint32(16, offset, true)
  return new Blob([...local, ...directory, end.buffer], { type: 'application/zip' })
}
