from django.core.exceptions import ValidationError

def validate_decimal_places(value):
    str_val = str(value)
    if '.' in str_val:
        decimal_places = len(str_val.split('.')[1])
        if decimal_places > 2:
            raise ValidationError('Ensure that there are no more than 2 decimal places.')
