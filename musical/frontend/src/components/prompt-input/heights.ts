



export const MAX_INPUT_LINES = 5;



export const MIN_INPUT_LINES = 3;


export function inputMaxHeight(lineHeight: number, padY: number): number {
  return lineHeight * MAX_INPUT_LINES + padY;
}


export function inputMinHeight(lineHeight: number, padY: number): number {
  return lineHeight * MIN_INPUT_LINES + padY;
}
