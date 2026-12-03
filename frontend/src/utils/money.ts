/**
 * Money display helpers. The API sends amounts as decimal strings ("1234.50");
 * paise integers are used for arithmetic. Never parse money into a float.
 */

const GROUPING = new Intl.NumberFormat('en-IN')

function groupIndian(whole: bigint): string {
  return GROUPING.format(whole)
}

/** Format integer paise as ₹1,23,456.00. */
export function formatINR(paise: number | bigint): string {
  const value = BigInt(paise)
  const negative = value < 0n
  const abs = negative ? -value : value
  const whole = abs / 100n
  const fraction = (abs % 100n).toString().padStart(2, '0')
  return `${negative ? '-' : ''}₹${groupIndian(whole)}.${fraction}`
}

/** Format an API decimal string ("1234.5") as ₹1,234.50 without going through floats. */
export function formatINRFromDecimal(amount: string): string {
  const match = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(amount.trim())
  if (!match) throw new Error(`Invalid amount: ${amount}`)
  const [, sign, whole, fraction = ''] = match
  const paise = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'))
  return formatINR(sign ? -paise : paise)
}
